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

from image_correction.bounded_drift_calibration import CalibrationError
from image_correction.bounded_drift_scoring import _digest, _guard, _object, _read
from image_correction.n4_pilot import ingest_archive, run_pilot
from image_correction.n4_preservation import (
    N4PilotSettings,
    approved_manifest,
    cuda_memory,
    release_cuda,
)

# Protocol-bound: computational changes permitted without changing frozen metrics.
COMPUTE_FIELDS = frozenset(
    {
        "device",
        "dtype",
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


def seal_gpu(
    *,
    code_root: Path,
    primary_freeze: Path,
    primary_freeze_sha256: str,
    primary_profile: Path,
    profile_path: Path,
    profile_sha256: str,
    output: Path,
) -> dict[str, Any]:
    """Artifact/compute-only continuation of the single registered CPU primary."""
    root = Path(code_root.absolute())
    freeze = _object(_read(root, primary_freeze, _digest(primary_freeze_sha256, "primary freeze")))
    primary = _object(
        _read(root, primary_profile, _digest(freeze["profile_sha256"], "primary profile"))
    )
    settings = N4PilotSettings.model_validate_json(
        _read(root, profile_path, _digest(profile_sha256, "GPU profile"))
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
    freeze.update(
        stage="ready_for_gpu_comparison",
        profile_sha256=profile_sha256,
        primary_freeze_sha256=primary_freeze_sha256,
        model_variant=settings.model_variant,
        model_repository=manifest.repository,
        model_revision=manifest.revision,
        artifact_manifest_sha256=settings.model_manifest_sha256,
        exploratory=True,
        selected=False,
        promoted=False,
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
) -> dict[str, Any]:
    """One model invocation; write success, setup failure, interrupt or no-CUDA evidence."""
    if not math.isfinite(driver_timeout_seconds) or driver_timeout_seconds <= 0:
        raise CalibrationError("positive finite driver timeout required")
    root = Path(code_root.absolute())
    output = _guard(root, output)
    if not output.is_relative_to(root / ".tmp/calibration") or output.exists():
        raise CalibrationError("GPU output must be create-only under worktree .tmp/calibration")
    freeze = _object(_read(root, freeze_path, _digest(freeze_sha256, "GPU freeze")))
    settings = N4PilotSettings.model_validate_json(
        _read(root, profile_path, _digest(profile_sha256, "GPU profile"))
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
    ):
        raise CalibrationError("GPU comparison seal/profile mismatch")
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
        "schema_version": "n4-gpu-comparison-v1",
        "status": "not_run",
        "variant": settings.model_variant,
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
        },
        "vram_before": None,
        "vram_peak": None,
        "vram_after": None,
        "allocator_returned_to_baseline": None,
        "device_free_returned_to_baseline": None,
        "error": None,
        "limitations": [
            f"{len(rows)} exposed development/calibration rows; no variant selected or promoted",
            "scarce historical bads; source/role dependence; no held-out or threshold claim",
            "GPU float16 and size changes are exploratory; no comparison to CPU FP32 equivalence",
            "device-wide free VRAM can also change with other processes or CUDA context residency",
        ],
    }
    available = False
    before = None
    torch = None
    try:
        torch = _torch()
        report["environment"].update(torch=str(torch.__version__), cuda_runtime=torch.version.cuda)
        if not torch.cuda.is_available():
            report["status"] = "skipped_no_cuda"
        elif torch.cuda.device_count() != 1:
            raise CalibrationError("exactly one visible CUDA device required")
        else:
            available = True
            before = cuda_memory(torch)
            report["vram_before"] = before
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
        report["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
        report["error"] = {
            "type": type(error).__name__,
            "reason": str(error)
            if isinstance(error, CalibrationError)
            else "GPU/setup execution failed",
        }
    finally:
        if available and torch is not None:
            try:
                try:
                    report["vram_peak"] = {
                        "allocated_bytes": int(torch.cuda.max_memory_allocated()),
                        "reserved_bytes": int(torch.cuda.max_memory_reserved()),
                    }
                finally:
                    release_cuda(torch)
                after = cuda_memory(torch)
                report["vram_after"] = after
                released = before is not None and all(
                    after[name] <= before[name] for name in ("allocated_bytes", "reserved_bytes")
                )
                report["allocator_returned_to_baseline"] = released
                device_released = before is not None and after["free_bytes"] >= before["free_bytes"]
                report["device_free_returned_to_baseline"] = device_released
                if not released or not device_released:
                    report["status"] = "failed_release"
            except (Exception, KeyboardInterrupt) as error:
                report["status"] = "failed_release"
                report["release_error"] = type(error).__name__
                report["release_error_reason"] = (
                    str(error) if isinstance(error, CalibrationError) else "CUDA release failed"
                )
    _write(root, output, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    seal = commands.add_parser("seal")
    for name in (
        "code-root",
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
    run.add_argument("--driver-timeout-seconds", type=float, required=True)
    args = parser.parse_args()
    try:
        if args.command == "seal":
            seal_gpu(
                code_root=Path(args.code_root),
                primary_freeze=Path(args.primary_freeze),
                primary_freeze_sha256=args.primary_freeze_sha256,
                primary_profile=Path(args.primary_profile),
                profile_path=Path(args.profile),
                profile_sha256=args.profile_sha256,
                output=Path(args.output),
            )
            print(json.dumps({"status": "sealed", "selected": False, "promoted": False}))
            return 0
        report = run_gpu(
            project_root=Path(args.project_root),
            code_root=Path(args.code_root),
            freeze_path=Path(args.freeze),
            freeze_sha256=args.freeze_sha256,
            profile_path=Path(args.profile),
            profile_sha256=args.profile_sha256,
            output=Path(args.output),
            driver_timeout_seconds=args.driver_timeout_seconds,
        )
    except (ValueError, OSError, CalibrationError) as error:
        parser.exit(2, f"N4 GPU comparison refused: {error}\n")
    print(json.dumps({"status": report["status"], "variant": report["variant"], "selected": False}))
    return 0 if report["status"] in {"diagnostics_only", "completed_with_omissions"} else 3
