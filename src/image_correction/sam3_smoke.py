"""Explicit, bounded live validation for the managed SAM 3 service."""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from image_correction.wait_limits import bounded_wait

from .concurrency import ConcurrencySnapshot, failure_cause
from .image_headers import read_encoded_image_header
from .paths import ProjectPathError, resolve_project_path
from .qwen_smoke import _maximum_gpu_sample, _maximum_sample, _process_rss_bytes, _resource_sample
from .sam3_contracts import NormalizedBox, SamQuery, SamRequest, SamResponse, SamWorkItem
from .sam3_service import sam3_service_from_settings


class Sam3LiveSmokeError(RuntimeError):
    """Raised when the bounded SAM 3 smoke cannot produce trustworthy evidence."""


class Sam3SmokeService(Protocol):
    """The narrow managed-service surface needed by the live smoke runner."""

    def segment(self, work_item: SamWorkItem) -> SamResponse: ...

    def snapshot(self) -> ConcurrencySnapshot: ...

    def close(self, *, timeout_seconds: float = 5.0) -> None: ...

    def lifecycle_snapshot(self) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class Sam3SmokeCase:
    """One public fixture name and its bounded, typed SAM request."""

    name: str
    filename: str
    query: SamQuery
    expected: str


@dataclass(frozen=True, slots=True)
class Sam3LiveSmokeResult:
    """Non-sensitive completion evidence written by an explicit live command."""

    evidence_path: Path
    passed: bool
    case_count: int
    concurrent_overlap_observed: bool
    scheduler: ConcurrencySnapshot
    service_stopped: bool


class _ResourceMonitor:
    """Sample process and board resources during bounded live work only."""

    def __init__(
        self,
        pid: int,
        gpu_ids: tuple[int, ...],
        *,
        cadence_seconds: float,
        owned_process_ids: Callable[[], tuple[int, ...]] = lambda: (),
    ) -> None:
        # The cadence is a caller value (command argument): finite and positive, no source cap.
        if (
            isinstance(cadence_seconds, bool)
            or not isinstance(cadence_seconds, (int, float))
            or not math.isfinite(cadence_seconds)
            or cadence_seconds <= 0
        ):
            raise ValueError("resource monitor cadence must be a finite positive number")
        self._pid = pid
        self._gpu_ids = gpu_ids
        self._cadence_seconds = cadence_seconds
        self._owned_process_ids = owned_process_ids
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._samples: list[dict[str, object]] = []
        self._thread = threading.Thread(
            target=self._run,
            name="sam3-live-resource-monitor",
            daemon=False,
        )
        self._started = False

    def start(self) -> None:
        if self._started:
            raise RuntimeError("resource monitor is already running")
        self._started = True
        self._thread.start()

    def stop(self) -> None:
        if not self._started:
            return
        self._stop.set()
        # ``nvidia-smi`` sampling is independently bounded at five seconds; allow
        # that in-flight call to finish before declaring the owned monitor stuck.
        self._thread.join(timeout=6.0)
        if self._thread.is_alive():
            raise Sam3LiveSmokeError("SAM 3 resource monitor did not stop")

    @property
    def samples(self) -> tuple[dict[str, object], ...]:
        with self._lock:
            return tuple(self._samples)

    @property
    def cadence_seconds(self) -> float:
        return self._cadence_seconds

    @property
    def stopped(self) -> bool:
        return self._started and not self._thread.is_alive()

    def _run(self) -> None:
        while True:
            sample = _sample_owned_resources(self._pid, self._gpu_ids, self._owned_process_ids())
            with self._lock:
                self._samples.append(sample)
            if self._stop.wait(bounded_wait(self._cadence_seconds)):
                return


def sam3_smoke_cases() -> tuple[Sam3SmokeCase, ...]:
    """Build the bounded smoke matrix only when the live command requests it."""

    left_saucepan_box = NormalizedBox(x0=0.02, y0=0.47, x1=0.44, y1=0.78)
    oven_handle_negative_box = NormalizedBox(x0=0.28, y0=0.05, x1=0.73, y1=0.14)
    return (
        Sam3SmokeCase(
            "red_ceramic_mug_text",
            "mugs-edge-multi.png",
            SamQuery(
                query_id="red-mug-text",
                text="red ceramic mug",
                max_candidates=32,
            ),
            "detected",
        ),
        Sam3SmokeCase(
            "left_saucepan_positive_box",
            "pots-boxes.png",
            SamQuery(
                query_id="left-saucepan-positive-box",
                boxes=(left_saucepan_box,),
                box_labels=(1,),
                max_candidates=32,
            ),
            "detected",
        ),
        Sam3SmokeCase(
            "cooking_pot_negative_oven_handle",
            "pots-boxes.png",
            SamQuery(
                query_id="cooking-pot-negative-oven-handle",
                text="cooking pot",
                boxes=(oven_handle_negative_box,),
                box_labels=(0,),
                max_candidates=32,
            ),
            "detected",
        ),
        Sam3SmokeCase(
            "red_ceramic_mug_multi_instance",
            "mugs-edge-multi.png",
            SamQuery(
                query_id="red-mug-multi",
                text="red ceramic mug",
                selection="all",
                max_candidates=32,
            ),
            "multiple_detected",
        ),
        Sam3SmokeCase(
            "car_absent_meadow",
            "meadow-negative.png",
            SamQuery(
                query_id="car-absent",
                text="car",
                max_candidates=32,
            ),
            "not_detected",
        ),
        Sam3SmokeCase(
            "orange_cat_occlusion",
            "cat-occlusion.png",
            SamQuery(
                query_id="orange-cat-occlusion",
                text="orange cat",
                max_candidates=32,
            ),
            "detected",
        ),
    )


def run_sam3_live_smoke(
    resolved: object,
    *,
    fixture_directory: str | Path,
    output_directory: str | Path,
    resource_cadence_seconds: float,
    service_factory: Callable[[object], Sam3SmokeService] = sam3_service_from_settings,
) -> Sam3LiveSmokeResult:
    """Run declared fixture cases, then prove compatible concurrent service work."""

    settings = getattr(resolved, "settings", None)
    paths = getattr(resolved, "project_paths", None)
    if settings is None or paths is None:
        raise ValueError("resolved SAM 3 settings are invalid")
    segmentation = settings.segmentation
    if segmentation is None or segmentation.deployment_mode != "managed_local":
        raise Sam3LiveSmokeError("SAM 3 live smoke requires a managed local profile")
    try:
        fixture_root = resolve_project_path(
            paths.root,
            fixture_directory,
            approved_directories={"runs"},
            require_exists=True,
        )
        output = resolve_project_path(
            paths.root,
            output_directory,
            approved_directories={"runs"},
        )
    except ProjectPathError as error:
        raise Sam3LiveSmokeError(
            "SAM 3 smoke fixture or output path must be project-local"
        ) from error
    if not fixture_root.is_dir():
        raise Sam3LiveSmokeError("SAM 3 fixture path must be a project-local directory")
    output.mkdir(parents=True, exist_ok=True)
    cases = tuple(
        _load_case(
            fixture_root,
            case,
            segmentation.end_to_end_deadline_seconds,
            segmentation.max_image_pixels,
        )
        for case in sam3_smoke_cases()
    )
    service = service_factory(resolved)
    owned_process_ids = getattr(service, "_owned_process_ids", lambda: ())
    samples = [_sample_owned_resources(os.getpid(), _gpu_ids(segmentation), owned_process_ids())]
    monitor = _ResourceMonitor(
        os.getpid(),
        _gpu_ids(segmentation),
        cadence_seconds=resource_cadence_seconds,
        owned_process_ids=owned_process_ids,
    )
    summaries: list[dict[str, object]] = []
    scheduler: ConcurrencySnapshot | None = None
    service_stopped = False
    failure: Exception | None = None
    close_failure: Exception | None = None
    total_started = time.monotonic()
    concurrent_pair_seconds: float | None = None
    lifecycle: dict[str, object] = {}
    monitor.start()
    try:
        for case, item in cases:
            started = time.monotonic()
            response = service.segment(item)
            elapsed = time.monotonic() - started
            _validate_response(item, response)
            query_result = response.results[0]
            startup_seconds, inference_seconds = _last_worker_phases(service)
            summaries.append(
                {
                    "case": case.name,
                    "fixture_sha256": item.request.image_sha256,
                    "image_size": [item.request.image_width, item.request.image_height],
                    "query_kind": _query_kind(case.query),
                    "expected": case.expected,
                    "status": query_result.status,
                    "candidate_count": len(query_result.candidates),
                    "passed": _case_passes(
                        case.expected, query_result.status, len(query_result.candidates)
                    ),
                    "elapsed_seconds": round(elapsed, 6),
                    "worker_startup_seconds": startup_seconds,
                    "worker_inference_seconds": inference_seconds,
                }
            )
            samples.append(
                _sample_owned_resources(os.getpid(), _gpu_ids(segmentation), owned_process_ids())
            )
        concurrent_summaries, concurrent_pair_seconds = _run_compatible_pair(service, cases[0][1])
        summaries.extend(concurrent_summaries)
        samples.append(
            _sample_owned_resources(os.getpid(), _gpu_ids(segmentation), owned_process_ids())
        )
        scheduler = service.snapshot()
        overlap = scheduler.max_batch_size >= 2 or scheduler.max_active_batches >= 2
        passed = all(item["passed"] is True for item in summaries) and overlap
    except Exception as error:
        failure = error
    finally:
        try:
            service.close()
        except Exception as error:
            close_failure = error
        finally:
            monitor.stop()
            samples.extend(monitor.samples)
            after_close = service.snapshot()
            lifecycle = service.lifecycle_snapshot()
            service_stopped = (
                after_close.worker_count == 0
                and after_close.active_batches == 0
                and after_close.queue_depth == 0
                and lifecycle.get("cleanup_verified") is True
                and not owned_process_ids()
            )
            samples.append(
                _sample_owned_resources(os.getpid(), _gpu_ids(segmentation), owned_process_ids())
            )

    if failure is None and close_failure is not None:
        failure = close_failure
    if failure is not None:
        _write_evidence(
            output / "sam3-live-smoke-failure.json",
            _failure_payload(
                settings,
                summaries,
                samples,
                failure,
                service_stopped,
                monitor,
                total_started,
                concurrent_pair_seconds,
                lifecycle,
                after_close,
            ),
        )
        raise Sam3LiveSmokeError("SAM 3 live smoke failed before completing all cases") from failure
    if not service_stopped:
        _write_evidence(
            output / "sam3-live-smoke-failure.json",
            _failure_payload(
                settings,
                summaries,
                samples,
                Sam3LiveSmokeError("SAM 3 workers remained active after close"),
                False,
                monitor,
                total_started,
                concurrent_pair_seconds,
                lifecycle,
                after_close,
            ),
        )
        raise Sam3LiveSmokeError("SAM 3 workers remained active after close")
    if scheduler is None:
        raise AssertionError("SAM 3 smoke completed without scheduler evidence")
    evidence = {
        "evidence_type": "gpu_live",
        "test": "sam3_live_smoke",
        "passed": passed and service_stopped,
        "profile": settings.profile,
        "runtime": {
            "backend": segmentation.backend,
            "model_repository": segmentation.artifact_repository,
            "model_revision": segmentation.artifact_revision,
            "transformers_version": "5.17.0",
            "device": segmentation.device,
            "dtype": segmentation.dtype,
            "platform": platform.platform(),
            "python_version": sys.version.split()[0],
        },
        "cases": summaries,
        "total_wall_seconds": round(time.monotonic() - total_started, 6),
        "concurrent_pair_seconds": concurrent_pair_seconds,
        "cached_feature_behavior": {
            "configured": segmentation.reuse_vision_features,
            "observable": False,
            "result": "not_observable_through_managed_service",
        },
        "scheduler": _snapshot_payload(scheduler),
        "scheduler_after_close": _snapshot_payload(after_close),
        "compute_lifecycle": lifecycle,
        "service_stopped": service_stopped,
        "resource_monitor": {
            "cadence_seconds": monitor.cadence_seconds,
            "sample_count": len(monitor.samples),
            "thread_exited": monitor.stopped,
        },
        "resource_samples": samples,
        "peak_process_rss_bytes": _maximum_sample(samples, "process_rss_bytes"),
        "peak_compute_children_rss_bytes": _maximum_sample(samples, "compute_children_rss_bytes"),
        "peak_parent_and_compute_rss_bytes": _maximum_sample(
            samples, "parent_and_compute_rss_bytes"
        ),
        "peak_board_gpu_used_mib": _maximum_gpu_sample(samples),
        "cloud_called": False,
        "credential_loaded": False,
        "private_input_persisted": False,
    }
    evidence_path = output / "sam3-live-smoke.json"
    _write_evidence(evidence_path, evidence)
    return Sam3LiveSmokeResult(
        evidence_path=evidence_path,
        passed=bool(evidence["passed"]),
        case_count=len(summaries),
        concurrent_overlap_observed=scheduler.max_batch_size >= 2
        or scheduler.max_active_batches >= 2,
        scheduler=scheduler,
        service_stopped=service_stopped,
    )


def _last_worker_phases(service: Sam3SmokeService) -> tuple[float | None, float | None]:
    """Return the most recent worker's spawn-to-ready and ready-to-result durations."""

    workers = service.lifecycle_snapshot().get("workers")
    if not isinstance(workers, list) or not workers:
        return None, None
    worker = workers[0]
    if not isinstance(worker, dict):
        return None, None
    phases = (worker.get("last_startup_seconds"), worker.get("last_inference_seconds"))
    return (
        round(phases[0], 6) if isinstance(phases[0], float) else None,
        round(phases[1], 6) if isinstance(phases[1], float) else None,
    )


def _load_case(
    fixture_root: Path,
    case: Sam3SmokeCase,
    timeout_seconds: float,
    max_image_pixels: int,
) -> tuple[Sam3SmokeCase, SamWorkItem]:
    path = fixture_root / case.filename
    try:
        data = path.read_bytes()
    except OSError as error:
        raise Sam3LiveSmokeError("a required SAM 3 fixture is unavailable") from error
    try:
        header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
    except ValueError as error:
        raise Sam3LiveSmokeError("a SAM 3 fixture is not a readable image") from error
    width, height = header.width, header.height
    if width < 1 or height < 1:
        raise Sam3LiveSmokeError("a SAM 3 fixture has invalid dimensions")
    digest = hashlib.sha256(data).hexdigest()
    request = SamRequest(
        request_id=f"sam3-smoke-{case.name}",
        image_id=f"sam3-fixture-{case.name}",
        image_sha256=digest,
        image_width=width,
        image_height=height,
        queries=(case.query,),
        timeout_seconds=timeout_seconds,
    )
    return case, SamWorkItem(request=request, image_bytes=data)


def _run_compatible_pair(
    service: Sam3SmokeService, source: SamWorkItem
) -> tuple[list[dict[str, object]], float]:
    configured_deadline = getattr(
        getattr(service, "config", None),
        "end_to_end_deadline_seconds",
        source.request.timeout_seconds,
    )
    request_deadline_seconds = min(source.request.timeout_seconds, configured_deadline)
    # Cold model loading belongs to the request budget. Two extra seconds cover
    # caller/barrier coordination, shared by both callers rather than per join.
    wait_bound_seconds = request_deadline_seconds + 2.0
    started = time.monotonic()
    completion_deadline = started + wait_bound_seconds

    def remaining_seconds() -> float:
        return max(0.0, completion_deadline - time.monotonic())

    barrier = threading.Barrier(3)
    responses: list[SamResponse] = []
    errors: list[BaseException] = []

    def submit(index: int) -> None:
        request = source.request.model_copy(update={"request_id": f"sam3-smoke-concurrent-{index}"})
        item = SamWorkItem(request=request, image_bytes=source.image_bytes)
        try:
            barrier.wait(timeout=bounded_wait(remaining_seconds()))
            response = service.segment(item)
            _validate_response(item, response)
            responses.append(response)
        except BaseException as error:
            errors.append(error)

    callers = [threading.Thread(target=submit, args=(index,)) for index in (1, 2)]
    for caller in callers:
        caller.start()
    barrier.wait(timeout=bounded_wait(remaining_seconds()))
    for caller in callers:
        caller.join(timeout=bounded_wait(remaining_seconds()))
        if caller.is_alive():
            raise Sam3LiveSmokeError("SAM 3 compatible calls did not finish before their deadline")
    if errors:
        raise Sam3LiveSmokeError("SAM 3 compatible concurrent calls failed") from errors[0]
    if len(responses) != 2:
        raise Sam3LiveSmokeError("SAM 3 compatible calls returned an incomplete result set")
    return [
        {
            "case": "compatible_concurrent_calls",
            "fixture_sha256": source.request.image_sha256,
            "image_size": [source.request.image_width, source.request.image_height],
            "query_kind": _query_kind(source.request.queries[0]),
            "expected": "two_bound_responses",
            "status": "completed",
            "candidate_count": sum(len(response.results[0].candidates) for response in responses),
            "passed": True,
            "elapsed_seconds": None,
            "request_deadline_seconds": request_deadline_seconds,
            "wait_bound_seconds": wait_bound_seconds,
        }
    ], time.monotonic() - started


def _validate_response(item: SamWorkItem, response: SamResponse) -> None:
    if response.request_id != item.request.request_id or response.image_id != item.request.image_id:
        raise Sam3LiveSmokeError("SAM 3 returned a response bound to another request")
    if len(response.results) != len(item.request.queries):
        raise Sam3LiveSmokeError("SAM 3 returned an unexpected query result count")
    if any(
        result.query_id != query.query_id
        for result, query in zip(response.results, item.request.queries, strict=True)
    ):
        raise Sam3LiveSmokeError("SAM 3 returned a response bound to another query")


def _case_passes(expected: str, status: str, candidates: int) -> bool:
    if expected == "not_detected":
        return status == "not_detected" and candidates == 0
    if expected == "multiple_detected":
        return status == "detected" and candidates >= 2
    return status in {"detected", "review_required"} and candidates >= 1


def _query_kind(query: SamQuery) -> str:
    if query.text is not None and query.boxes:
        return "text_and_boxes"
    if query.boxes:
        return "boxes"
    return "text"


def _gpu_ids(segmentation: object) -> tuple[int, ...]:
    configured = getattr(segmentation, "gpu_ids", ())
    return tuple(configured) if isinstance(configured, tuple) else ()


def _snapshot_payload(snapshot: ConcurrencySnapshot) -> Mapping[str, int]:
    return {
        "admitted": snapshot.admitted,
        "completed": snapshot.completed,
        "rejected": snapshot.rejected,
        "active_batches": snapshot.active_batches,
        "queue_depth": snapshot.queue_depth,
        "worker_count": snapshot.worker_count,
        "max_active_batches": snapshot.max_active_batches,
        "max_batch_size": snapshot.max_batch_size,
    }


def _failure_payload(
    settings: object,
    summaries: Sequence[Mapping[str, object]],
    samples: list[dict[str, object]],
    error: Exception,
    service_stopped: bool,
    monitor: _ResourceMonitor,
    total_started: float,
    concurrent_pair_seconds: float | None,
    lifecycle: dict[str, object],
    after_close: ConcurrencySnapshot,
) -> dict[str, object]:
    return {
        "evidence_type": "gpu_live",
        "test": "sam3_live_smoke",
        "passed": False,
        "profile": getattr(settings, "profile", None),
        "completed_cases": list(summaries),
        "error_type": type(error).__name__,
        "failure_cause": failure_cause(error),
        "service_stopped": service_stopped,
        "compute_lifecycle": lifecycle,
        "scheduler_after_close": _snapshot_payload(after_close),
        "total_wall_seconds": round(time.monotonic() - total_started, 6),
        "concurrent_pair_seconds": concurrent_pair_seconds,
        "resource_monitor": {
            "cadence_seconds": monitor.cadence_seconds,
            "sample_count": len(monitor.samples),
            "thread_exited": monitor.stopped,
        },
        "resource_samples": samples,
        "peak_process_rss_bytes": _maximum_sample(samples, "process_rss_bytes"),
        "peak_compute_children_rss_bytes": _maximum_sample(samples, "compute_children_rss_bytes"),
        "peak_parent_and_compute_rss_bytes": _maximum_sample(
            samples, "parent_and_compute_rss_bytes"
        ),
        "peak_board_gpu_used_mib": _maximum_gpu_sample(samples),
        "cloud_called": False,
        "credential_loaded": False,
        "private_input_persisted": False,
    }


def _sample_owned_resources(
    pid: int,
    gpu_ids: tuple[int, ...],
    owned_process_ids: tuple[int, ...],
) -> dict[str, object]:
    """Sum all owned job/group members, including venv proxies, without publishing PIDs."""

    owned_process_ids = tuple(sorted(set(owned_process_ids)))
    sample = _resource_sample(pid, gpu_ids)
    rss = [_process_rss_bytes(child) for child in owned_process_ids]
    sample["compute_children_observed"] = len(owned_process_ids)
    sample["compute_children_running"] = sum(value is not None for value in rss)
    child_total = sum(value for value in rss if value is not None)
    sample["compute_children_rss_bytes"] = (
        child_total if all(value is not None for value in rss) else None
    )
    parent_rss = sample.get("process_rss_bytes")
    sample["parent_and_compute_rss_bytes"] = (
        parent_rss + child_total
        if isinstance(parent_rss, int) and all(value is not None for value in rss)
        else None
    )
    return sample


def _write_evidence(path: Path, payload: Mapping[str, object]) -> None:
    encoded = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    try:
        with path.open("xb") as handle:
            handle.write(encoded)
            handle.flush()
    except FileExistsError as error:
        raise Sam3LiveSmokeError("SAM 3 live smoke evidence path already exists") from error
