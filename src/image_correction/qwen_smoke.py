"""Bounded live image-dependence smoke test for a managed Qwen service."""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from image_correction.audit_plan import Recommendation
from image_correction.audit_service import (
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
)
from image_correction.concurrency import failure_cause
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.paths import resolve_project_path
from image_correction.qwen_client import (
    LocalImageAttachment,
    ManagedQwenClientPool,
    QwenClientError,
)
from image_correction.qwen_service import (
    QwenSupervisorPool,
    managed_qwen_supervisor_pool,
)
from image_correction.vlm_evidence import CompletionUsageRecord
from image_correction.vlm_prompts import (
    ImageManifestEntry,
    RenderedVlmPrompt,
    VlmPromptRenderer,
)
from image_correction.vlm_runtime import VlmStageRole, runtime_adapter
from image_correction.wait_limits import bounded_wait


class _WindowsProcessMemoryCounters(ctypes.Structure):
    """Stable ctypes identity shared by concurrent Windows resource samplers."""

    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class QwenLiveSmokeError(RuntimeError):
    """Redacted live-smoke failure whose evidence remains project-local."""


class VisionSmokeObservation(BaseModel):
    """Minimal semantic output used only to prove image-bearing transport."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    subject: Literal["fox", "car", "other"]
    dominant_color: str = Field(min_length=1, max_length=64)
    object_count: StrictInt = Field(ge=0)


@dataclass(frozen=True, slots=True)
class QwenLiveSmokeResult:
    """Machine-readable evidence from one two-image managed-runtime smoke."""

    evidence_path: Path
    passed: bool
    startup_seconds: float
    inference_seconds: tuple[float, float]
    observations: tuple[VisionSmokeObservation, VisionSmokeObservation]
    service_stopped: bool


@dataclass(frozen=True, slots=True)
class QwenAuditSmokeResult:
    """Evidence from one real V06 AuditPlan no-op test."""

    evidence_path: Path
    passed: bool
    recommendation: str
    requirement_count: int
    service_stopped: bool


class QwenConcurrencyObservation(BaseModel):
    """Small strict result schema for arbitrary fixture-bearing concurrency calls."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    image_reviewed: Literal[True]
    visual_summary: str = Field(min_length=1, max_length=256)


@dataclass(frozen=True, slots=True)
class QwenConcurrencySmokeResult:
    """Evidence that two independently owned Qwen calls overlapped in request time."""

    evidence_path: Path
    passed: bool
    overlap_seconds: float
    concurrent_wall_seconds: float
    parallel_slots: int
    service_stopped: bool


@dataclass(frozen=True, slots=True)
class _ConcurrentCallResult:
    """Private in-memory timing and provenance for one concurrency smoke call."""

    owner_run_id: str
    started: float
    ended: float
    result: QwenConcurrencyObservation
    raw_responses: tuple[dict[str, object], ...]
    bound: bool


_CONCURRENCY_STARTUP_OVERHEAD_SECONDS = 5.0


def _concurrency_timeout_bounds(vision: object) -> tuple[float, float, float]:
    """Derive bounded startup, request-gate and join waits from validated config."""

    startup = getattr(vision, "startup_timeout_seconds", None)
    request = getattr(vision, "request_timeout_seconds", None)
    if (
        isinstance(startup, bool)
        or not isinstance(startup, (int, float))
        or isinstance(request, bool)
        or not isinstance(request, (int, float))
        or not math.isfinite(startup)
        or not math.isfinite(request)
        or startup <= 0
        or request <= 0
    ):
        raise ValueError("Qwen concurrency timeout settings are invalid")
    startup_wait = float(startup) + _CONCURRENCY_STARTUP_OVERHEAD_SECONDS
    request_wait = float(request)
    return startup_wait, request_wait, startup_wait + request_wait


def run_qwen_concurrency_smoke(
    resolved: ResolvedRuntimeSettings,
    *,
    first_image: str | Path,
    second_image: str | Path,
    output_directory: str | Path,
) -> QwenConcurrencySmokeResult:
    """Run two leased image-bearing calls and require overlapping request lifetimes."""

    if resolved.settings.require_vision().deployment_mode != "managed_local":
        raise QwenLiveSmokeError("concurrency smoke requires a managed local Qwen profile")
    output = resolve_project_path(
        resolved.project_paths.root,
        output_directory,
        approved_directories={"runs"},
    )
    output.mkdir(parents=True, exist_ok=True)
    attachments = (
        _image_attachment(resolved, first_image, "concurrency-image-1"),
        _image_attachment(resolved, second_image, "concurrency-image-2"),
    )
    pool = managed_qwen_supervisor_pool(resolved)
    clients = ManagedQwenClientPool(resolved, pool=pool)
    parallel_slots = min(item.parallel_slots for item in pool.supervisors)
    if parallel_slots < 2:
        raise QwenLiveSmokeError("concurrency smoke requires at least two Qwen parallel slots")
    startup_wait, request_wait, join_wait = _concurrency_timeout_bounds(
        resolved.settings.require_vision()
    )
    lease_barrier = threading.Barrier(3)
    request_gate = threading.Event()
    results: list[_ConcurrentCallResult | None] = [None, None]
    errors: list[BaseException] = []
    resource_samples = [_resource_sample(None, resolved.settings.execution.gpu_ids)]
    pair_started = 0.0
    max_active_leases = 0
    server_pid_observed = False
    startup_started = time.perf_counter()
    startup_to_both_leases_seconds: float | None = None

    run_token = _run_token()

    def invoke(index: int, attachment: LocalImageAttachment) -> None:
        owner_run_id = f"qwen-concurrency-smoke-{run_token}-{index + 1}"
        try:
            with clients.session(stage="base") as session:
                lease_barrier.wait(timeout=bounded_wait(startup_wait))
                if not request_gate.wait(timeout=bounded_wait(request_wait)):
                    raise QwenLiveSmokeError("Qwen concurrency request gate did not open")
                started = time.perf_counter()
                prompt = _concurrency_prompt(attachment.manifest)
                validated = session.client.request_validated(
                    prompt=prompt,
                    images=(attachment,),
                    owner_run_id=owner_run_id,
                    validator=QwenConcurrencyObservation.model_validate,
                    expected_schema=QwenConcurrencyObservation.model_json_schema(),
                )
                ended = time.perf_counter()
                raw: tuple[dict[str, object], ...] = tuple(
                    {
                        "stage": item.stage,
                        "sha256": item.sha256,
                        "utf8_bytes": item.utf8_bytes,
                        "model": item.model,
                        "finish_reason": item.finish_reason,
                        "usage": _usage_json(item.usage),
                        "evidence_write_failed": item.evidence_write_failed,
                    }
                    for item in validated.raw_responses
                )
                results[index] = _ConcurrentCallResult(
                    owner_run_id=owner_run_id,
                    started=started,
                    ended=ended,
                    result=validated.value,
                    raw_responses=raw,
                    bound=bool(validated.raw_responses)
                    and all(item.owner_run_id == owner_run_id for item in validated.raw_responses),
                )
        except BaseException as error:
            errors.append(error)
            lease_barrier.abort()

    callers = [
        threading.Thread(target=invoke, args=(index, attachment), name=f"qwen-concurrency-{index}")
        for index, attachment in enumerate(attachments)
    ]
    try:
        for caller in callers:
            caller.start()
        lease_barrier.wait(timeout=bounded_wait(startup_wait))
        pair_started = time.perf_counter()
        startup_to_both_leases_seconds = pair_started - startup_started
        max_active_leases = sum(item.active_leases for item in pool.supervisors)
        selected_pids = [item.owned_pid for item in pool.supervisors if item.owned_pid is not None]
        server_pid_observed = bool(selected_pids)
        resource_samples.append(
            _resource_sample(
                selected_pids[0] if selected_pids else None,
                resolved.settings.execution.gpu_ids,
            )
        )
        request_gate.set()
        for caller in callers:
            caller.join(timeout=bounded_wait(join_wait))
            if caller.is_alive():
                raise QwenLiveSmokeError(
                    "Qwen concurrency calls did not finish before their deadline"
                )
        if errors:
            raise QwenLiveSmokeError("Qwen concurrency call failed") from errors[0]
        if any(item is None for item in results):
            raise QwenLiveSmokeError("Qwen concurrency calls returned incomplete evidence")
    except BaseException as error:
        lease_barrier.abort()
        request_gate.set()
        for caller in callers:
            caller.join(timeout=bounded_wait(join_wait))
        _stop_qwen_pool(pool)
        resource_samples.append(_resource_sample(None, resolved.settings.execution.gpu_ids))
        _write_new_evidence(
            output / "qwen-concurrency-smoke-failure.json",
            {
                "evidence_type": "gpu_live",
                "test": "qwen_concurrency",
                "passed": False,
                "error_type": type(error).__name__,
                "failure_cause": failure_cause(error),
                "parallel_slots": parallel_slots,
                "max_active_leases": max_active_leases,
                "startup_to_both_leases_seconds": startup_to_both_leases_seconds,
                "service_stopped": _pool_stopped(pool),
                "resource_samples": resource_samples,
                "cloud_called": False,
                "credential_loaded": False,
            },
        )
        if isinstance(error, QwenLiveSmokeError):
            raise
        raise QwenLiveSmokeError("Qwen concurrency smoke failed") from error
    finally:
        _stop_qwen_pool(pool)

    completed = tuple(item for item in results if item is not None)
    first, second = completed
    concurrent_wall_seconds = max(first.ended, second.ended) - pair_started
    overlap_seconds = max(0.0, min(first.ended, second.ended) - max(first.started, second.started))
    service_stopped = _pool_stopped(pool)
    resource_samples.append(_resource_sample(None, resolved.settings.execution.gpu_ids))
    duration_sum = sum(item.ended - item.started for item in completed)
    request_overlap_observed = overlap_seconds > 0
    passed = (
        parallel_slots >= 2
        and max_active_leases >= 2
        and request_overlap_observed
        and all(item.bound for item in completed)
        and service_stopped
    )
    evidence = {
        "evidence_type": "gpu_live",
        "test": "qwen_concurrency",
        "passed": passed,
        "profile": resolved.settings.profile,
        "parallel_slots": parallel_slots,
        "server_pid_observed": server_pid_observed,
        "max_active_leases": max_active_leases,
        "startup_to_both_leases_seconds": round(startup_to_both_leases_seconds or 0.0, 6),
        "startup_wait_seconds": startup_wait,
        "request_wait_seconds": request_wait,
        "join_wait_seconds": join_wait,
        "calls": [
            {
                "owner_run_id": item.owner_run_id,
                "start_perf_counter": round(item.started, 6),
                "end_perf_counter": round(item.ended, 6),
                "duration_seconds": round(item.ended - item.started, 6),
                "result_bound": item.bound,
                "response_hashes": item.raw_responses,
            }
            for item in completed
        ],
        "overlap_seconds": round(overlap_seconds, 6),
        "request_time_overlap_observed": request_overlap_observed,
        "concurrent_wall_seconds": round(concurrent_wall_seconds, 6),
        "sum_call_durations_seconds": round(duration_sum, 6),
        "wall_less_than_sum_durations": concurrent_wall_seconds < duration_sum,
        "gpu_kernel_concurrency_claimed": False,
        "service_stopped": service_stopped,
        "resource_samples": resource_samples,
        "peak_process_rss_bytes": _maximum_sample(resource_samples, "process_rss_bytes"),
        "peak_board_gpu_used_mib": _maximum_gpu_sample(resource_samples),
        "cloud_called": False,
        "credential_loaded": False,
    }
    evidence_path = output / "qwen-concurrency-smoke.json"
    _write_new_evidence(evidence_path, evidence)
    return QwenConcurrencySmokeResult(
        evidence_path=evidence_path,
        passed=passed,
        overlap_seconds=overlap_seconds,
        concurrent_wall_seconds=concurrent_wall_seconds,
        parallel_slots=parallel_slots,
        service_stopped=service_stopped,
    )


def run_qwen_image_dependence_smoke(
    resolved: ResolvedRuntimeSettings,
    *,
    fox_image: str | Path,
    car_image: str | Path,
    output_directory: str | Path,
) -> QwenLiveSmokeResult:
    """Run real inference on two distinct images and always release the server."""

    if resolved.settings.require_vision().deployment_mode != "managed_local":
        raise QwenLiveSmokeError("live smoke requires a managed local Qwen profile")
    output = resolve_project_path(
        resolved.project_paths.root,
        output_directory,
        approved_directories={"runs"},
    )
    output.mkdir(parents=True, exist_ok=True)
    attachments = (
        _image_attachment(resolved, fox_image, "smoke-fox"),
        _image_attachment(resolved, car_image, "smoke-car"),
    )
    pool = managed_qwen_supervisor_pool(resolved)
    clients = ManagedQwenClientPool(resolved, pool=pool)
    observations: list[VisionSmokeObservation] = []
    raw_responses: list[dict[str, object]] = []
    inference_seconds: list[float] = []
    resource_samples: list[dict[str, object]] = [
        _resource_sample(None, resolved.settings.execution.gpu_ids)
    ]
    run_token = _run_token()
    startup_started = time.monotonic()
    startup_seconds = 0.0
    service_pid: int | None = None
    try:
        with clients.session(stage="base") as session:
            startup_seconds = time.monotonic() - startup_started
            service_pid = session.supervisor.owned_pid
            resource_samples.append(
                _resource_sample(service_pid, resolved.settings.execution.gpu_ids)
            )
            for index, attachment in enumerate(attachments, start=1):
                prompt = _smoke_prompt(attachment.manifest)
                started = time.monotonic()
                result = session.client.request_validated(
                    prompt=prompt,
                    images=(attachment,),
                    owner_run_id=f"qwen-smoke-{run_token}-{index}",
                    validator=VisionSmokeObservation.model_validate,
                    expected_schema=VisionSmokeObservation.model_json_schema(),
                )
                inference_seconds.append(time.monotonic() - started)
                observations.append(result.value)
                resource_samples.append(
                    _resource_sample(service_pid, resolved.settings.execution.gpu_ids)
                )
                raw_responses.extend(
                    {
                        "stage": item.stage,
                        "sha256": item.sha256,
                        "utf8_bytes": item.utf8_bytes,
                        "model": item.model,
                        "finish_reason": item.finish_reason,
                        "usage": _usage_json(item.usage),
                        "evidence_write_failed": item.evidence_write_failed,
                        "content": item.content,
                    }
                    for item in result.raw_responses
                )
    except QwenClientError as error:
        _stop_qwen_pool(pool)
        _write_new_evidence(
            output / "qwen-image-dependence-failure.json",
            {
                "evidence_type": "gpu_live",
                "test": "qwen_image_dependence",
                "passed": False,
                "error_code": error.code,
                "failure_cause": failure_cause(error),
                "service_stopped": _pool_stopped(pool),
                "responses": [
                    {
                        "stage": item.stage,
                        "sha256": item.sha256,
                        "utf8_bytes": item.utf8_bytes,
                        "model": item.model,
                        "finish_reason": item.finish_reason,
                        "usage": _usage_json(item.usage),
                        "evidence_write_failed": item.evidence_write_failed,
                        "content": item.content,
                    }
                    for item in error.raw_responses
                ],
                "cloud_called": False,
                "credential_loaded": False,
            },
        )
        raise QwenLiveSmokeError(f"Qwen live inference failed: {error.code}") from error
    finally:
        _stop_qwen_pool(pool)

    service_stopped = _pool_stopped(pool)
    resource_samples.append(_resource_sample(service_pid, resolved.settings.execution.gpu_ids))
    result_tuple = (observations[0], observations[1])
    timing_tuple = (inference_seconds[0], inference_seconds[1])
    passed = (
        result_tuple[0].subject == "fox" and result_tuple[1].subject == "car" and service_stopped
    )
    vision = resolved.settings.require_vision()
    evidence = {
        "evidence_type": "gpu_live",
        "test": "qwen_image_dependence",
        "passed": passed,
        "profile": resolved.settings.profile,
        "runtime": vision.runtime,
        "runtime_release": vision.runtime_release,
        "runtime_revision": vision.runtime_revision,
        "request_settings": _request_settings_json(resolved, "base"),
        "model_revision": vision.artifact_revision,
        "device": vision.server_device,
        "service_pid": service_pid,
        "service_stopped": service_stopped,
        "startup_seconds": startup_seconds,
        "inference_seconds": timing_tuple,
        "observations": [item.model_dump(mode="json") for item in result_tuple],
        "responses": raw_responses,
        "resource_samples": resource_samples,
        "peak_process_rss_bytes": _maximum_sample(resource_samples, "process_rss_bytes"),
        "peak_board_gpu_used_mib": _maximum_gpu_sample(resource_samples),
        "cloud_called": False,
        "credential_loaded": False,
    }
    evidence_path = output / "qwen-image-dependence.json"
    _write_new_evidence(evidence_path, evidence)
    return QwenLiveSmokeResult(
        evidence_path=evidence_path,
        passed=passed,
        startup_seconds=startup_seconds,
        inference_seconds=timing_tuple,
        observations=result_tuple,
        service_stopped=service_stopped,
    )


def run_qwen_audit_smoke(
    resolved: ResolvedRuntimeSettings,
    *,
    source_image: str | Path,
    original_prompt: str,
    output_directory: str | Path,
) -> QwenAuditSmokeResult:
    """Run one full validated audit against a known matching generated image."""

    if resolved.settings.require_vision().deployment_mode != "managed_local":
        raise QwenLiveSmokeError("audit smoke requires a managed local Qwen profile")
    output = resolve_project_path(
        resolved.project_paths.root,
        output_directory,
        approved_directories={"runs"},
    )
    output.mkdir(parents=True, exist_ok=True)
    relative_output = output.relative_to(resolved.project_paths.root).as_posix()
    source = _image_attachment(resolved, source_image, "audit-smoke-source")
    config_policy = resolved.settings.policy
    execution = resolved.settings.execution
    request = CorrectionRequest(
        request_id=f"qwen-audit-smoke-{_run_token()}",
        original_prompt=original_prompt,
        source_image_id=source.manifest.image_id,
        source_sha256=source.manifest.sha256,
        source_size=ImageSize(
            width=source.manifest.width,
            height=source.manifest.height,
        ),
        user_selections={},
        explicit_reference_ids=(),
        policy=CorrectionPolicy(
            allow_cloud=False,
            allow_pose_change=config_policy.allow_pose_change,
            allow_layout_change=config_policy.allow_layout_change,
            allow_global_edit=config_policy.allow_global_edit,
            placement_approval=config_policy.placement_approval,
            preservation_mode=config_policy.preservation_mode,
            require_same_size=config_policy.require_same_size,
            reference_asset_paste=False,
            generated_region_reinsert=False,
            max_edit_rounds=execution.max_edit_rounds,
            max_extra_vlm_calls=execution.max_extra_vlm_calls,
        ),
        provider_profile_id=resolved.settings.profile,
        output_dir=relative_output,
        upstream_metadata={
            "fixture_kind": "imagegen",
            "fixture_id": "sprint2-fox",
        },
    )
    pool = managed_qwen_supervisor_pool(resolved)
    clients = ManagedQwenClientPool(resolved, pool=pool)
    samples = [_resource_sample(None, execution.gpu_ids)]
    try:
        with clients.session(stage="audit") as session:
            audit = QwenAuditService(
                paths=resolved.project_paths,
                renderer=VlmPromptRenderer(resolved.project_paths.root),
                client_context=lambda: nullcontext(session.client),
                # The Sprint 2 smoke audits without a trusted ledger.
                protocol="full_audit_plan_v06",
            )
            samples.append(_resource_sample(session.supervisor.owned_pid, execution.gpu_ids))
            result = audit.audit(
                AuditInvocation(
                    request=request,
                    source_image=source,
                    change_kind_ceiling=config_policy.change_kind_ceiling,
                )
            )
            samples.append(_resource_sample(session.supervisor.owned_pid, execution.gpu_ids))
    except AuditExecutionError as error:
        _stop_qwen_pool(pool)
        _write_new_evidence(
            output / "qwen-audit-smoke-failure.json",
            {
                "evidence_type": "gpu_live",
                "test": "qwen_audit_plan",
                "passed": False,
                "error_code": error.code,
                "failure_cause": failure_cause(error),
                "raw_response_artifact_count": len(error.artifacts),
                "service_stopped": _pool_stopped(pool),
            },
        )
        raise QwenLiveSmokeError(f"Qwen audit smoke failed: {error.code}") from error
    finally:
        _stop_qwen_pool(pool)
    samples.append(_resource_sample(None, execution.gpu_ids))
    passed = (
        result.plan.recommendation is Recommendation.UNCHANGED
        and not result.plan.edits
        and not result.plan.regions
        and not result.plan.open_questions
        and not result.plan.retrieval_requests
        and _pool_stopped(pool)
    )
    evidence = {
        "evidence_type": "gpu_live",
        "test": "qwen_audit_plan",
        "passed": passed,
        "profile": resolved.settings.profile,
        "runtime": resolved.settings.require_vision().runtime,
        "request_settings": _request_settings_json(resolved, "audit"),
        "service_stopped": _pool_stopped(pool),
        "plan": result.plan.model_dump(mode="json"),
        "prompt_templates": [
            {
                "prompt_id": item.prompt_id,
                "revision": item.revision,
                "sha256": item.sha256,
            }
            for item in result.prompt.templates
        ],
        "raw_response_artifacts": [
            {
                "artifact_id": item.artifact_id,
                "owner_job_id": item.owner_job_id,
                "kind": item.kind.value,
                "run_directory": item.run_directory,
                "relative_path": item.relative_path,
                "sha256": item.sha256,
            }
            for item in result.raw_response_artifacts
        ],
        "resource_samples": samples,
        "peak_process_rss_bytes": _maximum_sample(samples, "process_rss_bytes"),
        "peak_board_gpu_used_mib": _maximum_gpu_sample(samples),
        "cloud_called": False,
        "credential_loaded": False,
    }
    evidence_path = output / "qwen-audit-smoke.json"
    _write_new_evidence(evidence_path, evidence)
    return QwenAuditSmokeResult(
        evidence_path=evidence_path,
        passed=passed,
        recommendation=result.plan.recommendation.value,
        requirement_count=len(result.plan.requirements),
        service_stopped=_pool_stopped(pool),
    )


def _run_token() -> str:
    """Return a per-invocation token so repeated smokes never share an owner ID."""

    return uuid4().hex[:12]


def _usage_json(usage: CompletionUsageRecord | None) -> dict[str, object] | None:
    """Return token counts and reasoning hashes; reasoning text is never included."""

    if usage is None:
        return None
    return {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "reasoning_tokens": usage.reasoning_tokens,
        "reasoning_tokens_source": usage.reasoning_tokens_source,
        "reasoning_present": usage.reasoning_present,
        "reasoning_utf8_bytes": usage.reasoning_utf8_bytes,
        "reasoning_sha256": usage.reasoning_sha256,
    }


def _request_settings_json(
    resolved: ResolvedRuntimeSettings, stage: VlmStageRole
) -> dict[str, object]:
    """Return the exact per-runtime wire fields this smoke stage sent."""

    vision = resolved.settings.require_vision()
    parameters = vision.request_parameters(stage)
    return {
        "stage_role": stage,
        "wire_fields": runtime_adapter(vision.runtime).request_fields(parameters).wire_payload(),
    }


def _image_attachment(
    resolved: ResolvedRuntimeSettings,
    configured_path: str | Path,
    image_id: str,
) -> LocalImageAttachment:
    path = resolve_project_path(
        resolved.project_paths.root,
        configured_path,
        approved_directories={"runs"},
        require_exists=True,
    )
    data = path.read_bytes()
    width, height = _png_dimensions(data)
    return LocalImageAttachment(
        manifest=ImageManifestEntry(
            label="SOURCE",
            image_id=image_id,
            sha256=hashlib.sha256(data).hexdigest(),
            width=width,
            height=height,
        ),
        path=path,
    )


def _png_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise QwenLiveSmokeError("live smoke input must be a valid PNG")
    width, height = struct.unpack(">II", data[16:24])
    if width < 1 or height < 1:
        raise QwenLiveSmokeError("live smoke PNG dimensions are invalid")
    return width, height


def _smoke_prompt(image: ImageManifestEntry) -> RenderedVlmPrompt:
    system = (
        "Inspect the supplied image. Return exactly one JSON object and no prose. "
        "Use subject='fox' for a fox, subject='car' for a car, otherwise 'other'."
    )
    user = (
        "Identify the single main subject, its dominant visible color, and the count "
        "of that main subject. Required keys: subject, dominant_color, object_count."
    )
    return RenderedVlmPrompt(
        stage="vision_smoke",
        system_text=system,
        user_text=user,
        images=(image,),
        templates=(),
        system_utf8_bytes=len(system.encode("utf-8")),
        user_utf8_bytes=len(user.encode("utf-8")),
    )


def _concurrency_prompt(image: ImageManifestEntry) -> RenderedVlmPrompt:
    """Request a small fixture-agnostic schema while retaining the image binding."""

    system = (
        "Inspect the supplied image. Return exactly one JSON object and no prose. "
        "Set image_reviewed to true and give a concise visible visual_summary."
    )
    user = "Confirm the supplied image was reviewed. Required keys: image_reviewed, visual_summary."
    return RenderedVlmPrompt(
        stage="vision_concurrency_smoke",
        system_text=system,
        user_text=user,
        images=(image,),
        templates=(),
        system_utf8_bytes=len(system.encode("utf-8")),
        user_utf8_bytes=len(user.encode("utf-8")),
    )


def _stop_qwen_pool(pool: QwenSupervisorPool) -> None:
    """Close the managed pool only after every admitted lease has released."""

    if all(supervisor.active_leases == 0 for supervisor in pool.supervisors):
        pool.stop()


def _pool_stopped(pool: QwenSupervisorPool) -> bool:
    return all(not supervisor.running for supervisor in pool.supervisors)


def _write_new_evidence(path: Path, payload: dict[str, object]) -> None:
    encoded = json.dumps(payload, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    try:
        with path.open("xb") as handle:
            handle.write(encoded)
            handle.flush()
    except FileExistsError as error:
        raise QwenLiveSmokeError("live smoke evidence path already exists") from error


def _resource_sample(
    pid: int | None,
    gpu_ids: tuple[int, ...],
) -> dict[str, object]:
    rss = _process_rss_bytes(pid)
    return {
        "phase_time_monotonic": round(time.monotonic(), 6),
        "process_running": rss is not None,
        "process_rss_bytes": rss,
        "board_gpu_memory": _gpu_memory_snapshot(gpu_ids),
    }


# Protocol-bound Windows access rights and wait result (winnt.h / synchapi.h).
_PROCESS_QUERY_INFORMATION = 0x0400
_PROCESS_VM_READ = 0x0010
_SYNCHRONIZE = 0x00100000
_WAIT_OBJECT_0 = 0x00000000
# Protocol-bound Linux task states (proc_pid_status(5)) of a process that has already ended:
# a zombie (exited, not yet reaped) and a dead task.
_ENDED_PROCESS_STATES = frozenset({"Z", "X"})


def _rss_from_proc_status(status_text: str) -> int | None:
    """Resident bytes from ``/proc/<pid>/status`` text; None once the process has ended."""
    rss: int | None = None
    for line in status_text.splitlines():
        if line.startswith("State:"):
            fields = line.split()
            if len(fields) > 1 and fields[1] in _ENDED_PROCESS_STATES:
                return None
        elif line.startswith("VmRSS:"):
            rss = int(line.split()[1]) * 1_024
    return rss


def _process_rss_bytes(pid: int | None) -> int | None:
    """Resident bytes of a running process, or None when it is gone, ended or unreadable.

    A process that has already exited still reads as present while any handle to its object
    is open (zombie on POSIX, a held process object on Windows), so its exit state is checked
    before its memory is read. Reap checks treat None as "gone".
    """
    if pid is None or pid <= 0:
        return None
    if os.name == "posix":
        try:
            return _rss_from_proc_status(Path(f"/proc/{pid}/status").read_text(encoding="utf-8"))
        except (OSError, ValueError, IndexError):
            return None
    if os.name != "nt":
        return None

    windows_loader = getattr(ctypes, "windll", None)
    if windows_loader is None:
        return None
    try:
        kernel32 = windows_loader.kernel32
        psapi = windows_loader.psapi
        open_process = kernel32.OpenProcess
        get_process_memory_info = psapi.GetProcessMemoryInfo
        close_handle = kernel32.CloseHandle
        wait_for_single_object = kernel32.WaitForSingleObject
        open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        open_process.restype = wintypes.HANDLE
        wait_for_single_object.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        wait_for_single_object.restype = wintypes.DWORD
        get_process_memory_info.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(_WindowsProcessMemoryCounters),
            wintypes.DWORD,
        )
        get_process_memory_info.restype = wintypes.BOOL
        close_handle.argtypes = (wintypes.HANDLE,)
        close_handle.restype = wintypes.BOOL
    except (AttributeError, TypeError):
        return None
    handle = open_process(
        _PROCESS_QUERY_INFORMATION | _PROCESS_VM_READ | _SYNCHRONIZE,
        False,
        pid,
    )
    if not handle:
        return None
    counters = _WindowsProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    try:
        # Only a signalled process object means "exited"; a failed or any other wait result
        # falls through to the memory read so an unknown state never reads as gone.
        if wait_for_single_object(handle, 0) == _WAIT_OBJECT_0:
            return None
        if not get_process_memory_info(
            handle,
            ctypes.byref(counters),
            counters.cb,
        ):
            return None
        return int(counters.WorkingSetSize)
    finally:
        close_handle(handle)


class MissedSamples:
    """Count unanswered resource samples against the configured run of misses.

    One answered sample ends a run of misses, so only a sampler that stays blind for longer
    than the profile allows (``qualification.max_consecutive_missed_samples``) fails its run.
    """

    def __init__(self, max_consecutive: int) -> None:
        if type(max_consecutive) is not int or max_consecutive < 0:
            raise ValueError("missed sample limit must be a nonnegative integer")
        self._max_consecutive = max_consecutive
        self._consecutive = 0
        self.total = 0

    def answered(self) -> None:
        self._consecutive = 0

    def missed(self) -> bool:
        """Record one miss; return whether the run may go on."""

        self.total += 1
        self._consecutive += 1
        return self._consecutive <= self._max_consecutive


def sample_or_miss[Sample](
    sample: Callable[[], Sample], misses: MissedSamples, miss: type[Exception]
) -> Sample | None:
    """Return one sample, or None for a tolerated miss; ``miss`` is what an unanswered one raises.

    The error of the miss that exceeds the limit propagates unchanged.
    """

    try:
        value = sample()
    except miss:
        if not misses.missed():
            raise
        return None
    misses.answered()
    return value


def required_sample[Sample](
    sample: Callable[[], Sample],
    misses: MissedSamples,
    miss: type[Exception],
    *,
    poll_seconds: float,
) -> Sample:
    """Repeat a sample the run cannot do without until it answers or the limit is exceeded."""

    while (value := sample_or_miss(sample, misses, miss)) is None:
        time.sleep(bounded_wait(poll_seconds))
    return value


def _gpu_memory_snapshot(gpu_ids: tuple[int, ...]) -> list[dict[str, object]]:
    executable = shutil.which("nvidia-smi")
    if executable is None or not gpu_ids:
        return []
    try:
        completed = subprocess.run(
            (
                executable,
                "--query-gpu=index,name,memory.total,memory.used,driver_version",
                "--format=csv,noheader,nounits",
            ),
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if completed.returncode != 0:
        return []
    selected = set(gpu_ids)
    samples: list[dict[str, object]] = []
    for line in completed.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 5:
            continue
        try:
            index, total, used = int(parts[0]), int(parts[2]), int(parts[3])
        except ValueError:
            continue
        if index in selected:
            samples.append(
                {
                    "index": index,
                    "name": parts[1],
                    "memory_total_mib": total,
                    "memory_used_mib": used,
                    "driver_version": parts[4],
                }
            )
    return samples


def _maximum_sample(samples: list[dict[str, object]], key: str) -> int | None:
    values: list[int] = []
    for item in samples:
        value = item.get(key)
        if isinstance(value, int):
            values.append(value)
    return max(values) if values else None


def _maximum_gpu_sample(samples: list[dict[str, object]]) -> int | None:
    values: list[int] = []
    for sample in samples:
        board = sample.get("board_gpu_memory")
        if not isinstance(board, list):
            continue
        for gpu in board:
            if not isinstance(gpu, dict):
                continue
            value = gpu.get("memory_used_mib")
            if isinstance(value, int):
                values.append(value)
    return max(values) if values else None
