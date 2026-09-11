"""Bounded live image-dependence smoke test for a managed Qwen service."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from image_correction.audit_plan import Recommendation
from image_correction.audit_service import (
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
)
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.paths import resolve_project_path
from image_correction.qwen_client import (
    LocalImageAttachment,
    QwenClientError,
    qwen_client_from_settings,
)
from image_correction.qwen_service import (
    QwenServerSupervisor,
    managed_qwen_server_config,
)
from image_correction.vlm_prompts import (
    ImageManifestEntry,
    RenderedVlmPrompt,
    VlmPromptRenderer,
)


class QwenLiveSmokeError(RuntimeError):
    """Redacted live-smoke failure whose evidence remains project-local."""


class VisionSmokeObservation(BaseModel):
    """Minimal semantic output used only to prove image-bearing transport."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    subject: Literal["fox", "car", "other"]
    dominant_color: str = Field(min_length=1, max_length=64)
    object_count: StrictInt = Field(ge=0, le=100)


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


def run_qwen_image_dependence_smoke(
    resolved: ResolvedRuntimeSettings,
    *,
    fox_image: str | Path,
    car_image: str | Path,
    output_directory: str | Path,
) -> QwenLiveSmokeResult:
    """Run real inference on two distinct images and always release the server."""

    if resolved.settings.vision.deployment_mode != "managed_local":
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
    supervisor = QwenServerSupervisor(
        resolved.project_paths,
        managed_qwen_server_config(resolved),
    )
    observations: list[VisionSmokeObservation] = []
    raw_responses: list[dict[str, object]] = []
    inference_seconds: list[float] = []
    resource_samples: list[dict[str, object]] = [
        _resource_sample(None, resolved.settings.execution.gpu_ids)
    ]
    startup_started = time.monotonic()
    startup_seconds = 0.0
    service_pid: int | None = None
    try:
        with supervisor:
            startup_seconds = time.monotonic() - startup_started
            service_pid = supervisor.owned_pid
            resource_samples.append(
                _resource_sample(service_pid, resolved.settings.execution.gpu_ids)
            )
            with qwen_client_from_settings(resolved) as client:
                for index, attachment in enumerate(attachments, start=1):
                    prompt = _smoke_prompt(attachment.manifest)
                    started = time.monotonic()
                    result = client.request_validated(
                        prompt=prompt,
                        images=(attachment,),
                        owner_run_id=f"qwen-smoke-{index}",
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
                            "content": item.content,
                        }
                        for item in result.raw_responses
                    )
    except QwenClientError as error:
        supervisor.stop()
        _write_new_evidence(
            output / "qwen-image-dependence-failure.json",
            {
                "evidence_type": "gpu_live",
                "test": "qwen_image_dependence",
                "passed": False,
                "error_code": error.code,
                "service_stopped": not supervisor.running,
                "responses": [
                    {
                        "stage": item.stage,
                        "sha256": item.sha256,
                        "utf8_bytes": item.utf8_bytes,
                        "model": item.model,
                        "finish_reason": item.finish_reason,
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
        supervisor.stop()

    service_stopped = not supervisor.running
    resource_samples.append(_resource_sample(service_pid, resolved.settings.execution.gpu_ids))
    result_tuple = (observations[0], observations[1])
    timing_tuple = (inference_seconds[0], inference_seconds[1])
    passed = (
        result_tuple[0].subject == "fox" and result_tuple[1].subject == "car" and service_stopped
    )
    evidence = {
        "evidence_type": "gpu_live",
        "test": "qwen_image_dependence",
        "passed": passed,
        "profile": resolved.settings.profile,
        "runtime_revision": resolved.settings.vision.runtime_revision,
        "model_revision": resolved.settings.vision.artifact_revision,
        "device": resolved.settings.vision.server_device,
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

    if resolved.settings.vision.deployment_mode != "managed_local":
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
        request_id="qwen-audit-smoke",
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
    supervisor = QwenServerSupervisor(
        resolved.project_paths,
        managed_qwen_server_config(resolved),
    )
    samples = [_resource_sample(None, execution.gpu_ids)]
    audit = QwenAuditService(
        paths=resolved.project_paths,
        renderer=VlmPromptRenderer(resolved.project_paths.root),
        client_context=lambda: qwen_client_from_settings(resolved),
    )
    try:
        with supervisor:
            samples.append(_resource_sample(supervisor.owned_pid, execution.gpu_ids))
            result = audit.audit(AuditInvocation(request=request, source_image=source))
            samples.append(_resource_sample(supervisor.owned_pid, execution.gpu_ids))
    except AuditExecutionError as error:
        supervisor.stop()
        _write_new_evidence(
            output / "qwen-audit-smoke-failure.json",
            {
                "evidence_type": "gpu_live",
                "test": "qwen_audit_plan",
                "passed": False,
                "error_code": error.code,
                "raw_response_artifact_count": len(error.artifacts),
                "service_stopped": not supervisor.running,
            },
        )
        raise QwenLiveSmokeError(f"Qwen audit smoke failed: {error.code}") from error
    finally:
        supervisor.stop()
    samples.append(_resource_sample(supervisor.owned_pid, execution.gpu_ids))
    passed = (
        result.plan.recommendation is Recommendation.UNCHANGED
        and not result.plan.edits
        and not result.plan.regions
        and not result.plan.open_questions
        and not result.plan.retrieval_requests
        and not supervisor.running
    )
    evidence = {
        "evidence_type": "gpu_live",
        "test": "qwen_audit_plan",
        "passed": passed,
        "profile": resolved.settings.profile,
        "service_stopped": not supervisor.running,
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
        service_stopped=not supervisor.running,
    )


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


def _process_rss_bytes(pid: int | None) -> int | None:
    if pid is None or pid <= 0:
        return None
    if os.name == "posix":
        try:
            for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1_024
        except (OSError, ValueError, IndexError):
            return None
        return None
    if os.name != "nt":
        return None

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    windows_loader = getattr(ctypes, "windll", None)
    if windows_loader is None:
        return None
    kernel32 = windows_loader.kernel32
    psapi = windows_loader.psapi
    handle = kernel32.OpenProcess(0x0400 | 0x0010, False, pid)
    if not handle:
        return None
    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    try:
        if not psapi.GetProcessMemoryInfo(
            handle,
            ctypes.byref(counters),
            counters.cb,
        ):
            return None
        return int(counters.WorkingSetSize)
    finally:
        kernel32.CloseHandle(handle)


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
