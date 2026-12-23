"""One source, A then diagnostic B, in separate owned transient compute children.

No resize/composite/preservation score and no capability minting. Use --preflight-size
W H for a CPU-only exact-scalar lookup; many aligned rectangles (256x448, 320x576)
are unrepresentable. Full execution requires separate operator GPU authorization.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.metadata
import io
import json
import math
import platform
import shutil
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from PIL import Image

from image_correction.config import LocalEditorSettings, load_runtime_settings
from image_correction.contracts import ImageSize
from image_correction.editor_service import editor_resource_envelope_from_settings
from image_correction.flux2_smoke import _resources_returned
from image_correction.gpu_preflight import (
    RunBinding,
    add_preflight_argument,
    enforce_preflight,
    runtime_gpu_ids,
)
from image_correction.local_editor import EditorWorkItem
from image_correction.qwen21_editor import Qwen21ReferenceEditBackend, _SizedImage
from image_correction.qwen21_qualification import (
    BASE_IMPLEMENTATION_FILES,
    _await_gpu_return,
    _backend_config,
    _base_capabilities,
    _base_config_sha256,
    _files_sha256,
    _package_identity,
    _process_config,
    _prove_closure,
    _required_gpu_sample,
    _ResourceSampler,
    _route_resolved,
    qualification_environment,
    qwen21_request,
)
from image_correction.qwen_condition_diagnostic import QwenDiagnosticProcess
from image_correction.qwen_condition_size import (
    QwenSizingError,
    exact_condition_scalar,
)
from image_correction.qwen_smoke import MissedSamples
from image_correction.resource_envelope import _run_bounded_probe_process
from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)

# Safety-bound: exactly one source, A once then B once; no inference retry.
ARMS = (("A", "match_output"), ("B", "match_condition"))
psutil = importlib.import_module("psutil")


def positive_interval(value: str) -> float:
    interval = float(value)
    if not math.isfinite(interval) or interval <= 0:
        raise argparse.ArgumentTypeError("sampling interval must be finite and positive")
    return interval


def _listeners() -> list[dict[str, Any]]:
    return sorted(
        (
            {"pid": item.pid, "address": list(item.laddr)}
            for item in psutil.net_connections(kind="inet")
            if item.status == psutil.CONN_LISTEN
        ),
        key=lambda item: json.dumps(item, sort_keys=True),
    )


def _board_state(timeout_seconds: float) -> str:
    """Retain bounded default driver output, including its board process table."""
    executable = shutil.which("nvidia-smi")
    if executable is None:
        raise ValueError("NVIDIA driver inventory is unavailable")
    completed = _run_bounded_probe_process(
        (executable,),
        timeout_seconds=timeout_seconds,
        creation_flags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    if completed.returncode:
        raise ValueError("NVIDIA driver inventory failed")
    return completed.stdout.decode("utf-8", errors="strict")


def _write_json(path: Path, payload: object) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")


def _comparison_capabilities(identity: Any, digest: str, local: LocalEditorSettings) -> Any:
    """Forward the validated route's explicit reference-manifest policy."""
    required = local.reference_manifest_required
    if type(required) is not bool:
        raise ValueError("reference_manifest_required must be an explicit boolean")
    return _base_capabilities(
        identity,
        digest,
        0,
        False,
        local.prompt_contract,
        reference_manifest_required=required,
    )


def compare(arguments: argparse.Namespace) -> dict[str, Any]:
    """Run authorized operator work; GPU-facing boundaries are doubled in tests."""
    if type(arguments.seed) is not int or not 0 <= arguments.seed <= 0x7FFF_FFFF_FFFF_FFFF:
        raise ValueError("seed is outside the supported range")
    interval = positive_interval(str(arguments.sample_interval_seconds))
    resolved = load_runtime_settings(arguments.config, arguments.project_root)
    if resolved.config_path is None:
        raise ValueError("comparison requires a file-backed profile")
    root = resolved.project_paths.root
    selected = resolved.settings.editor.local_for_route(arguments.route_id)
    if (
        selected is None
        or selected.backend != "qwen_image_2_1"
        or selected.deployment_mode != "managed_local"
    ):
        raise ValueError("condition_size_policy_unqualified")
    if selected.gpu_ids is None or len(selected.gpu_ids) != 1:
        raise ValueError("one-image comparison requires one explicitly selected GPU")
    source_path = resolved.project_paths.resolve(
        arguments.source, approved_directories={"runs"}, require_exists=True
    )
    prompt_path = resolved.project_paths.resolve(
        arguments.prompt_file, approved_directories={"runs"}, require_exists=True
    )
    output = resolved.project_paths.resolve(
        arguments.output_directory, approved_directories={"runs"}
    )
    for path in (source_path, prompt_path):
        require_safe_project_artifact_path(
            path, project_root=root, must_exist=True, require_file=True
        )
    require_safe_project_artifact_path(
        output, project_root=root, must_exist=False, require_file=False
    )
    if output.exists():
        raise ValueError("comparison output directory must be new")
    source = read_bounded_project_file(
        source_path, max_bytes=selected.max_image_bytes, project_root=root
    )
    prompt = read_bounded_project_file(
        prompt_path, max_bytes=selected.max_prompt_characters * 4, project_root=root
    ).decode("utf-8")
    if not prompt.strip() or len(prompt) > selected.max_prompt_characters:
        raise ValueError("comparison prompt is outside configured bounds")
    with Image.open(io.BytesIO(source)) as opened:
        if getattr(opened, "n_frames", 1) != 1:
            raise ValueError("comparison source must be a single image")
        size = ImageSize(width=opened.width, height=opened.height)
    output.mkdir(parents=True, exist_ok=False)
    (output / "source.bin").write_bytes(source)
    report: dict[str, Any] = {
        "schema_version": "qwen21-condition-comparison-v1",
        "diagnostic_only": True,
        "production_capability_minted": False,
        "route_id": arguments.route_id,
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "seed": arguments.seed,
        "sample_interval_seconds": interval,
        "rgba_output_conversion": "flatten_over_white",
        "environment": {
            "platform": platform.platform(),
            "python": sys.version,
            "executable": str(Path(sys.executable).resolve()),
            "packages": {
                name: importlib.metadata.version(name)
                for name in ("diffusers", "weellm", "psutil", "Pillow")
            },
        },
        "implementation_sha256": _files_sha256(BASE_IMPLEMENTATION_FILES),
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "profile_sha256": hashlib.sha256(Path(resolved.config_path).read_bytes()).hexdigest(),
        "arms": {arm: {"status": "not_run"} for arm, _ in ARMS},
    }
    failed = False
    for arm, policy in ARMS:
        if failed:
            break
        entry: dict[str, Any] = report["arms"][arm]
        adapter = None
        sampler = None
        try:
            payload = selected.model_dump(mode="python")
            payload["qwen_image"]["condition_size_policy"] = policy
            payload["prompt_contract"]["condition_size_policy"] = policy
            local = LocalEditorSettings.model_validate(payload)
            arm_resolved = _route_resolved(resolved, local)
            _write_json(output / f"profile-{arm}.json", local.model_dump(mode="json"))
            with qualification_environment(arm_resolved):
                envelope = editor_resource_envelope_from_settings(arm_resolved)
                backend = _backend_config(root, resolved.project_paths, local, envelope)
                process = _process_config(root, backend, local, envelope)
                if interval > process.startup_timeout_seconds + process.request_timeout_seconds:
                    raise ValueError("sampling interval exceeds run deadline")
                identity = _package_identity(resolved.project_paths, local)
                closure = (
                    _prove_closure(backend) if backend.safetensors_package_json is None else None
                )
                entry["artifact_identity"] = identity.model_dump(mode="json")
                entry["component_closure"] = (
                    closure.model_dump(mode="json") if closure else "verified_safetensors_package"
                )
                entry["config_sha256"] = _base_config_sha256(backend, process)
                capabilities = _comparison_capabilities(identity, entry["config_sha256"], local)
                request = qwen21_request(
                    f"qwen-condition-{arm}",
                    source,
                    size,
                    capabilities,
                    prompt=prompt,
                    seed=arguments.seed,
                )
                adapter = QwenDiagnosticProcess(process)
                adapter._validate_batch((EditorWorkItem(request),))
                assert isinstance(adapter._admission, Qwen21ReferenceEditBackend)
                misses = MissedSamples(
                    resolved.settings.qualification.max_consecutive_missed_samples
                )
                baseline = _required_gpu_sample(selected.gpu_ids[0], misses)
                before_ports = _listeners()
                assert local.resource_probe_timeout_seconds is not None
                before_board = _board_state(local.resource_probe_timeout_seconds)
                before_owned = adapter._owned_process_ids()
                sampled_pids: set[int] = set()
                sizing_plan = adapter._admission.sizing_plan(request, diagnostic=True)
                entry.update(
                    {
                        "before_gpu": baseline.model_dump(mode="json"),
                        "before_ports": before_ports,
                        "before_board_processes": before_board,
                        "before_owned_pids": before_owned,
                        "preflight_plan": sizing_plan.model_dump(mode="json"),
                        "prompt_budget": asdict(
                            adapter._admission._check_prompt(
                                prompt,
                                [_SizedImage(size.width, size.height)],
                                sizing_plan.requested_output_size,
                                sizing_plan,
                            )
                        ),
                    }
                )

                def sample_process_ids(
                    owned_adapter: QwenDiagnosticProcess = adapter,
                    identifiers_seen: set[int] = sampled_pids,
                ) -> tuple[int, ...]:
                    identifiers = owned_adapter._owned_process_ids()
                    identifiers_seen.update(identifiers)
                    return identifiers

                sampler = _ResourceSampler(
                    selected.gpu_ids[0],
                    sample_process_ids,
                    deadline_seconds=adapter.end_to_end_timeout_seconds,
                    sample_interval_seconds=interval,
                )
                sampler.start()
                started = time.monotonic()
                result = adapter.run(request)
                entry["wall_seconds"] = time.monotonic() - started
                # Retention is independent of every subsequent cleanup/probe outcome.
                retained = result.model_dump(mode="json", exclude={"raw_png_base64"})
                retained["wall_seconds"] = entry["wall_seconds"]
                entry.update(retained)
                raw = base64.b64decode(result.raw_png_base64, validate=True)
                with (output / f"candidate-{arm}.png").open("xb") as stream:
                    stream.write(raw)
                _write_json(output / f"result-{arm}.json", retained)
                entry["inference_process"] = asdict(adapter.snapshot())
                _write_json(output / f"timing-{arm}.json", entry["inference_process"])
                sampler.sample_now()
                adapter.close()
                snapshot = adapter.snapshot()
                after = _await_gpu_return(
                    selected.gpu_ids[0],
                    baseline,
                    process,
                    qualification=resolved.settings.qualification,
                    misses=misses,
                )
                after_ports = _listeners()
                after_board = _board_state(local.resource_probe_timeout_seconds)
                after_owned = adapter._owned_process_ids()
                entry.update(
                    {
                        "process": asdict(snapshot),
                        "before_gpu": baseline.model_dump(mode="json"),
                        "after_gpu": after.model_dump(mode="json"),
                        "before_ports": before_ports,
                        "after_ports": after_ports,
                        "before_board_processes": before_board,
                        "after_board_processes": after_board,
                        "before_owned_pids": before_owned,
                        "after_owned_pids": after_owned,
                        "sampled_owned_pids": sorted(sampled_pids),
                        "sampled_peaks": dict(
                            zip(
                                ("board_vram_mib", "owned_tree_rss_bytes"),
                                sampler.peaks(),
                                strict=True,
                            )
                        ),
                    }
                )
                if (
                    snapshot.compute_child_alive
                    or not snapshot.compute_child_reaped
                    or not snapshot.cleanup_verified
                    or snapshot.io_worker_alive
                    or before_owned
                    or after_owned
                    or not sampled_pids
                    or min(sampler.peaks()) <= 0
                    or not _resources_returned(
                        baseline,
                        after,
                        qualification=resolved.settings.qualification,
                    )
                    or before_ports != after_ports
                ):
                    raise RuntimeError("arm teardown or memory/port baseline failed")
                entry["status"] = "completed"
        except Exception as error:
            entry["status"] = "failed"
            entry["error_code"] = getattr(error, "code", type(error).__name__)
            failed = True
        finally:

            def cleanup_failed(
                stage: str, error: Exception, arm_entry: dict[str, Any] = entry
            ) -> None:
                arm_entry.setdefault("cleanup_errors", {})[stage] = getattr(
                    error, "code", type(error).__name__
                )
                arm_entry["status"] = "failed"
                arm_entry["error_code"] = "cleanup_failed"

            if sampler is not None:
                try:
                    sampler.stop()
                except Exception as error:
                    cleanup_failed("sampler_stop", error)
                try:
                    entry["sampled_peaks"] = dict(
                        zip(
                            ("board_vram_mib", "owned_tree_rss_bytes"),
                            sampler.peaks(),
                            strict=True,
                        )
                    )
                except Exception as error:
                    cleanup_failed("sampler_peaks", error)
            if adapter is not None:
                try:
                    adapter.close()
                except Exception as error:
                    cleanup_failed("adapter_close", error)
                try:
                    entry["final_process"] = asdict(adapter.snapshot())
                except Exception as error:
                    cleanup_failed("adapter_snapshot", error)
            if entry["status"] == "failed":
                failed = True
            _write_json(output / f"arm-{arm}.json", entry)
    report["status"] = "failed" if failed else "completed"
    _write_json(output / "comparison.json", report)
    _write_json(
        output / "manifest.json",
        {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(output.iterdir())
            if p.is_file()
        },
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight-size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"))
    for name in ("project-root", "config", "route-id", "source", "prompt-file", "output-directory"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--sample-interval-seconds", type=positive_interval)
    # Not argparse-required: --preflight-size is a CPU-only lookup; the GPU mode refuses a
    # missing profile by name below.
    add_preflight_argument(parser, required=False)
    arguments = parser.parse_args(argv)
    if arguments.preflight_size:
        try:
            scalar = exact_condition_scalar(*arguments.preflight_size)
        except QwenSizingError as error:
            print(json.dumps({"status": "refused", "code": error.code}))
            return 2
        print(json.dumps({"status": "representable", "effective_condition_resolution": scalar}))
        return 0
    required = (
        "project_root",
        "config",
        "route_id",
        "source",
        "prompt_file",
        "output_directory",
        "seed",
        "sample_interval_seconds",
    )
    if any(getattr(arguments, name) is None for name in required):
        parser.error("all operator arguments are required unless --preflight-size is used")
    import image_correction

    if (
        not Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(__file__).resolve().parents[1] / "src")
    ):
        raise ValueError("comparison import origin differs from the selected checkout")
    # Step 1 of every GPU run (decision 337(2)): before any compute child starts.
    refused = enforce_preflight(
        arguments.project_root,
        arguments.preflight_profile,
        RunBinding(
            "qwen21_condition_size_compare",
            (arguments.config,),
            (arguments.output_directory,),
            groups=("editor_local",),
            gpu_ids=runtime_gpu_ids(arguments.project_root, (arguments.config,), ("editor_local",)),
        ),
    )
    if refused is not None:
        return refused
    report = compare(arguments)
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
