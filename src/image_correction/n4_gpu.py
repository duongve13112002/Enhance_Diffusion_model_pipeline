"""Exploratory one-variant GPU evaluator; exposed rows never select a model."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from image_correction.bounded_drift_calibration import CalibrationError
from image_correction.bounded_drift_scoring import _digest, _guard, _object, _read
from image_correction.n4_binding import (
    execution_binding,
    gpu_profile_bytes,
    predecessor_binding,
    startup_provenance,
    verify_execution,
)
from image_correction.n4_pilot import ingest_archive, run_pilot
from image_correction.n4_preservation import (
    N4PilotSettings,
    Precision,
    apply_cuda_precision,
    approved_manifest,
    cleanup_step,
    cuda_memory,
    error_evidence,
    precision_binding,
    release_cuda,
    select_precision,
    set_tf32,
    tf32_flags,
    warmup_cuda,
)

# Protocol-bound path; its operational values are required in the committed config.
RESOURCE_PROFILE = "configs/evaluation/r3-n4-gpu-resources.json"


class GpuResourcePolicy(BaseModel):
    """Conservative pre-load admission, not a measurement of peak model memory."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    dtype: Precision
    max_batch_size: int = Field(gt=0)
    max_input_long_side: int = Field(gt=0)
    workspace_bytes_per_batch: int = Field(gt=0)


def resource_policy(
    root: Path, settings: N4PilotSettings, dtype_override: str | None = None
) -> dict[str, Any]:
    policies = TypeAdapter(dict[str, GpuResourcePolicy]).validate_json(
        _read(root, root / RESOURCE_PROFILE)
    )
    if set(policies) != {"small", "base", "large", "giant"}:
        raise CalibrationError("resource profile requires all four explicit variants")
    policy = policies[settings.model_variant]
    if (
        (dtype_override is None and settings.dtype != policy.dtype)
        or settings.batch_size > policy.max_batch_size
        or max(settings.tile_px, settings.global_long_side) > policy.max_input_long_side
    ):
        raise CalibrationError("GPU dtype/batch/geometry exceeds configured resource profile")
    if dtype_override is not None and dtype_override != settings.dtype:
        raise CalibrationError("GPU dtype override differs from selected precision")
    return policy.model_dump(mode="json") | {"dtype": settings.dtype}


def admit_resources(
    root: Path, settings: N4PilotSettings, policy: dict[str, Any], free_bytes: int
) -> dict[str, Any]:
    manifest = approved_manifest(
        root, settings.model_manifest, settings.model_manifest_sha256, settings.model_variant
    )
    weights = next(
        item.size_bytes for item in manifest.files if item.filename == "model.safetensors"
    )
    if weights is None:
        raise CalibrationError("pinned weight size required for resource admission")
    if policy["dtype"] != settings.dtype:
        raise CalibrationError("admission dtype differs from selected precision")
    # Safety-bound conservative 16-bit reserve retains the full pinned F32 file
    # size (including header). F32 doubles it; do not infer cheaper conversion.
    dtype_bytes = 4 if settings.dtype == "float32" else 2
    weight_bytes = weights * dtype_bytes // 2
    workspace_bytes = policy["workspace_bytes_per_batch"] * settings.batch_size * dtype_bytes // 2
    required = weight_bytes + workspace_bytes
    if free_bytes < required:
        raise CalibrationError(
            "insufficient warmed free VRAM for pinned weights and workspace budget"
        )
    return {
        "policy": policy,
        "pinned_weight_bytes": weights,
        "dtype": settings.dtype,
        "dtype_bytes": dtype_bytes,
        "weight_reserve_bytes": weight_bytes,
        "workspace_reserve_bytes": workspace_bytes,
        "required_free_bytes": required,
        "observed_free_bytes": free_bytes,
        "peak_fit_verified": False,
    }


# Protocol-bound: computational changes permitted without changing frozen metrics.
COMPUTE_FIELDS = frozenset(
    {
        "device",
        "dtype",
        "allow_tf32",
        "batch_size",
        "model_variant",
        "cpu_threads",
        "model_manifest",
        "model_manifest_sha256",
        "model_cache_directory",
    }
)


def _write(root: Path, path: Path, value: dict[str, Any]) -> None:
    path = _guard(root, path)
    if not path.is_relative_to(root / ".tmp/calibration"):
        raise CalibrationError("GPU evidence must be under worktree .tmp/calibration")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def precision_output(output: Path, settings: N4PilotSettings) -> str:
    label = f"{settings.model_variant}-{settings.dtype}"
    if f"-{label}-" not in output.name:
        raise CalibrationError("GPU output name must include selected variant and dtype")
    return label


def seal_gpu(
    *,
    code_root: Path,
    project_root: Path,
    implementation_commit: str,
    primary_freeze: Path,
    primary_freeze_sha256: str,
    primary_profile: Path,
    profile_path: Path,
    profile_sha256: str,
    output: Path,
    dtype: str | None = None,
    allow_tf32: bool | None = None,
) -> dict[str, Any]:
    """Artifact/compute-only continuation of the single registered CPU primary."""
    root = Path(code_root.absolute())
    binding = execution_binding(root, implementation_commit)
    predecessors = predecessor_binding(project_root, primary_freeze_sha256)
    freeze = _object(_read(root, primary_freeze, _digest(primary_freeze_sha256, "primary freeze")))
    primary = _object(
        _read(root, primary_profile, _digest(freeze["profile_sha256"], "primary profile"))
    )
    settings = select_precision(
        N4PilotSettings.model_validate_json(gpu_profile_bytes(root, profile_path, profile_sha256)),
        dtype,
        allow_tf32,
    )
    if freeze.get("stage") != "ready_for_cpu_pilot" or settings.device != "cuda":
        raise CalibrationError("GPU seal requires a CPU primary seal and CUDA profile")
    current = settings.model_dump(mode="json")
    if {k: v for k, v in current.items() if k not in COMPUTE_FIELDS} != {
        k: v for k, v in primary.items() if k not in COMPUTE_FIELDS
    }:
        raise CalibrationError("exploratory profile changed frozen metric definitions")
    if settings.model_manifest_sha256 is None:
        raise CalibrationError("complete artifact metadata and manifest-byte seal required")
    manifest = approved_manifest(
        root, settings.model_manifest, settings.model_manifest_sha256, settings.model_variant
    )
    resources = resource_policy(root, settings, dtype)
    label = precision_output(output, settings)
    freeze.update(
        stage="ready_for_gpu_comparison",
        gpu_execution=binding,
        predecessors=predecessors,
        continuation_protocol="n4-gpu-continuation-v3",
        precision=precision_binding(settings),
        variant_label=label,
        reviewed_implementation_commit=implementation_commit,
        profile_sha256=profile_sha256,
        primary_freeze_sha256=primary_freeze_sha256,
        model_variant=settings.model_variant,
        model_repository=manifest.repository,
        model_revision=manifest.revision,
        artifact_manifest_sha256=settings.model_manifest_sha256,
        exploratory=True,
        selected=False,
        promoted=False,
        gpu_resources=resources,
    )
    _write(root, output, freeze)
    return freeze


def _torch() -> Any:
    import torch

    return torch


def run_gpu(
    *,
    project_root: Path,
    code_root: Path,
    freeze_path: Path,
    freeze_sha256: str,
    profile_path: Path,
    profile_sha256: str,
    output: Path,
    driver_timeout_seconds: float,
    dtype: str | None = None,
    allow_tf32: bool | None = None,
) -> dict[str, Any]:
    """One model invocation; write success, setup failure, interrupt or no-CUDA evidence."""
    if not math.isfinite(driver_timeout_seconds) or driver_timeout_seconds <= 0:
        raise CalibrationError("positive finite driver timeout required")
    root = Path(code_root.absolute())
    output = _guard(root, output)
    if not output.is_relative_to(root / ".tmp/calibration") or output.exists():
        raise CalibrationError("GPU output must be create-only under worktree .tmp/calibration")
    freeze = _object(_read(root, freeze_path, _digest(freeze_sha256, "GPU freeze")))
    settings = select_precision(
        N4PilotSettings.model_validate_json(gpu_profile_bytes(root, profile_path, profile_sha256)),
        dtype,
        allow_tf32,
    )
    if (
        settings.device != "cuda"
        or freeze.get("stage") != "ready_for_gpu_comparison"
        or freeze.get("profile_sha256") != profile_sha256
        or freeze.get("model_variant") != settings.model_variant
        or freeze.get("artifact_manifest_sha256") != settings.model_manifest_sha256
        or freeze.get("exploratory") is not True
        or freeze.get("selected") is not False
        or freeze.get("promoted") is not False
        or freeze.get("precision") != precision_binding(settings)
        or freeze.get("continuation_protocol") != "n4-gpu-continuation-v3"
    ):
        raise CalibrationError("GPU comparison seal/profile mismatch")
    label = precision_output(output, settings)
    if freeze.get("variant_label") != label:
        raise CalibrationError("GPU seal variant/precision label mismatch")
    # Verify archive identity even when hardware is unavailable. No decode or model load.
    rows, _ = ingest_archive(Path(project_root.absolute()), freeze, settings)
    metrics_path = output.with_name(output.stem + ".metrics.json")
    if metrics_path.exists():
        raise CalibrationError("GPU metric output already exists")
    _write(
        root,
        root / ".tmp/calibration" / f".n4-gpu-attempt-{freeze_sha256}.json",
        {
            "state": "started",
            "freeze_sha256": freeze_sha256,
            "profile_sha256": profile_sha256,
        },
    )
    report: dict[str, Any] = {
        "schema_version": "n4-gpu-comparison-v3",
        "status": "not_run",
        "variant": settings.model_variant,
        "variant_label": label,
        "precision": precision_binding(settings),
        "exploratory": True,
        "selected": False,
        "promoted": False,
        "thresholds": None,
        "held_out": "not_run",
        "qualifying_fit": "insufficient_sample",
        "row_count": len(rows),
        "freeze_sha256": freeze_sha256,
        "profile_sha256": profile_sha256,
        "settings": settings.model_dump(mode="json"),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gpu_name": None,
            "driver": None,
            "torch": None,
            "cuda_runtime": None,
            "dtype": settings.dtype,
            "allow_tf32": settings.allow_tf32,
            "matmul_allow_tf32": None,
            "cudnn_allow_tf32": None,
        },
        "warmup": None,
        "resource_admission": None,
        "gpu_execution": freeze.get("gpu_execution"),
        "base_commit": freeze.get("base_commit"),
        "predecessors": freeze.get("predecessors"),
        "cleanup_failures": [],
        "vram_before": None,
        "vram_peak": None,
        "vram_after": None,
        "allocator_returned_to_baseline": None,
        "device_free_returned_to_baseline": None,
        "error": None,
        "limitations": [
            f"{len(rows)} exposed development/calibration rows; no variant selected or promoted",
            "scarce historical bads; source/role dependence; no held-out or threshold claim",
            "GPU precision and size changes are exploratory; no CPU FP32 equivalence claim",
            "device-wide free VRAM can also change with other processes or CUDA context residency",
        ],
    }
    available = False
    before = None
    torch = None
    primary: BaseException | None = None
    failures: list[tuple[str, BaseException]] = []
    previous_tf32: tuple[bool, bool] | None = None
    try:
        report["environment"]["startup"] = startup_provenance()
        verify_execution(root, freeze)
        resources = resource_policy(root, settings, dtype)
        if freeze.get("gpu_resources") != resources:
            raise CalibrationError("sealed GPU resource profile mismatch")
        torch = _torch()
        report["environment"].update(torch=str(torch.__version__), cuda_runtime=torch.version.cuda)
        if not torch.cuda.is_available():
            report["status"] = "skipped_no_cuda"
        elif torch.cuda.device_count() != 1:
            raise CalibrationError("exactly one visible CUDA device required")
        else:
            available = True
            previous_tf32 = tf32_flags(torch)
            report["environment"].update(apply_cuda_precision(torch, settings))
            report["warmup"] = warmup_cuda(torch, settings)
            before = report["warmup"]["post"]
            report["vram_before"] = before
            report["resource_admission"] = admit_resources(
                root, settings, resources, before["free_bytes"]
            )
            torch.cuda.reset_peak_memory_stats()
            report["environment"]["gpu_name"] = torch.cuda.get_device_name()
            driver = subprocess.run(
                ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                check=True,
                timeout=driver_timeout_seconds,
            )
            versions = sorted(set(driver.stdout.strip().splitlines()))
            if len(versions) != 1 or not versions[0]:
                raise CalibrationError("GPU driver version unavailable or ambiguous")
            report["environment"]["driver"] = versions[0]
            metrics = run_pilot(
                project_root=project_root,
                code_root=code_root,
                freeze_path=freeze_path,
                freeze_sha256=freeze_sha256,
                profile_path=profile_path,
                profile_sha256=profile_sha256,
                output=metrics_path,
                exploratory=True,
                dtype=dtype,
                allow_tf32=allow_tf32,
            )
            report["status"] = metrics["experiment_status"]
            if report["status"] == "diagnostics_only" and any(
                item["primary_outcome"] != "diagnostic_scored" for item in metrics["items"]
            ):
                report["status"] = "completed_with_omissions"
            report["pilot_report"] = metrics_path.relative_to(root).as_posix()
            report["pilot_report_sha256"] = hashlib.sha256(_read(root, metrics_path)).hexdigest()
            report["strata"] = metrics["strata"]
    except (Exception, KeyboardInterrupt) as error:
        primary = error
        if report["warmup"] is None:
            report["warmup"] = getattr(error, "n4_warmup_report", None)
        report["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
        report["error"] = error_evidence(error)
        failures.extend(getattr(error, "n4_cleanup_failures", []))
    finally:
        if available and torch is not None:

            def peak() -> None:
                report["vram_peak"] = {
                    "allocated_bytes": int(torch.cuda.max_memory_allocated()),
                    "reserved_bytes": int(torch.cuda.max_memory_reserved()),
                }

            cleanup_step(failures, "peak", peak)
            cleanup_step(failures, "cuda_release", lambda: release_cuda(torch))

            def measure() -> None:
                after = cuda_memory(torch)
                report["vram_after"] = after
                released = before is not None and all(
                    after[name] <= before[name] for name in ("allocated_bytes", "reserved_bytes")
                )
                report["allocator_returned_to_baseline"] = released
                device_released = before is not None and after["free_bytes"] >= before["free_bytes"]
                report["device_free_returned_to_baseline"] = device_released
                if not released or not device_released:
                    raise CalibrationError("strict CUDA release baseline not restored")

            cleanup_step(failures, "measurement", measure)
        if previous_tf32 is not None and torch is not None:
            cleanup_step(failures, "tf32_restore", lambda: set_tf32(torch, *previous_tf32))
        cleanup_step(failures, "execution_postflight", lambda: verify_execution(root, freeze))
        if failures:
            report["status"] = "failed_release"
            report["cleanup_failures"] = [
                {"owner": name, "type": type(error).__name__} for name, error in failures
            ]
            first = primary or failures[0][1]
            if report["error"] is None:
                report["error"] = error_evidence(first)
            report["release_error"] = type(failures[0][1]).__name__
            report["release_error_reason"] = (
                str(failures[0][1])
                if isinstance(failures[0][1], CalibrationError)
                else "owned release/postflight operation failed"
            )
        interrupts = ([primary] if primary is not None else []) + [error for _, error in failures]
        report["interrupt"] = next(
            (type(error).__name__ for error in interrupts if isinstance(error, KeyboardInterrupt)),
            None,
        )
    _write(root, output, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    seal = commands.add_parser("seal")
    for name in (
        "code-root",
        "project-root",
        "implementation-commit",
        "primary-freeze",
        "primary-freeze-sha256",
        "primary-profile",
        "profile",
        "profile-sha256",
        "output",
    ):
        seal.add_argument("--" + name, required=True)
    run = commands.add_parser("run")
    for name in (
        "project-root",
        "code-root",
        "freeze",
        "freeze-sha256",
        "profile",
        "profile-sha256",
        "output",
    ):
        run.add_argument("--" + name, required=True)
    run.add_argument("--implementation-commit", required=True)
    run.add_argument("--driver-timeout-seconds", type=float, required=True)
    for command in (seal, run):
        command.add_argument("--dtype", choices=("float32", "float16", "bfloat16"))
        command.add_argument("--allow-tf32", choices=("true", "false"))
    args = parser.parse_args()
    try:
        if args.command == "seal":
            seal_gpu(
                code_root=Path(args.code_root),
                project_root=Path(args.project_root),
                implementation_commit=args.implementation_commit,
                primary_freeze=Path(args.primary_freeze),
                primary_freeze_sha256=args.primary_freeze_sha256,
                primary_profile=Path(args.primary_profile),
                profile_path=Path(args.profile),
                profile_sha256=args.profile_sha256,
                output=Path(args.output),
                dtype=args.dtype,
                allow_tf32=None if args.allow_tf32 is None else args.allow_tf32 == "true",
            )
            print(json.dumps({"status": "sealed", "selected": False, "promoted": False}))
            return 0
        # Also enforce the explicit CLI commit when main is called without the bootstrap.
        execution_binding(Path(args.code_root), args.implementation_commit)
        report = run_gpu(
            project_root=Path(args.project_root),
            code_root=Path(args.code_root),
            freeze_path=Path(args.freeze),
            freeze_sha256=args.freeze_sha256,
            profile_path=Path(args.profile),
            profile_sha256=args.profile_sha256,
            output=Path(args.output),
            driver_timeout_seconds=args.driver_timeout_seconds,
            dtype=args.dtype,
            allow_tf32=None if args.allow_tf32 is None else args.allow_tf32 == "true",
        )
    except (ValueError, OSError, CalibrationError) as error:
        parser.exit(2, f"N4 GPU comparison refused: {error}\n")
    print(json.dumps({"status": report["status"], "variant": report["variant"], "selected": False}))
    return 0 if report["status"] in {"diagnostics_only", "completed_with_omissions"} else 3
