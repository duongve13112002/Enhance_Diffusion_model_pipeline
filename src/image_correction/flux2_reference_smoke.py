"""Opt-in, bounded FLUX.2 Klein reference-conditioning ablation trial (evaluation only).

This probe records raw candidates and resource evidence. It cannot create a
service capability, qualify a model-wide reference limit, or approve quality.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from contextlib import suppress
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, cast

from PIL import Image, ImageChops, ImageStat

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import bounded_wait

from .concurrency import failure_cause
from .config import load_runtime_settings
from .editor_process import (
    _process_tree_rss_bytes,
    project_editor_environment,
    project_editor_python,
)
from .editor_service import editor_resource_envelope_from_settings
from .flux2_artifacts import verify_flux2_artifact_bundle
from .flux2_editor import Flux2BackendConfig, Flux2KleinNativeMaskBackend, Flux2RawInferenceItem
from .flux2_smoke import (
    Flux2QualificationError,
    _backend_config,
    _gpu_sample,
    _process_config,
    _resources_returned,
    _write_new_bytes,
    _write_new_json,
)
from .image_headers import read_encoded_image_header
from .paths import resolve_project_path, resolve_project_root
from .process_origin import child_origin_refusal
from .qualification_settings import qualification_from_runtime
from .qwen_smoke import MissedSamples, required_sample, sample_or_miss
from .resources import initialize_owned_torch_precision
from .sam3_process_ownership import WindowsJob, WindowsOwnedProcess

_CASES = (("a", ("a",)), ("b", ("b",)), ("a_b", ("a", "b")))
_MAX_PROBE_SIDE = 512  # Test-only bound for one development-machine trial.
_POLL_SECONDS = 0.2  # Test-only sampling cadence; no runtime service setting.


class FluxReferenceProbeError(RuntimeError):
    """A redacted setup, inference or cleanup failure in the reference trial."""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _input_image(root: Path, path: Path, max_bytes: int, max_pixels: int) -> dict[str, Any]:
    selected = resolve_project_path(root, path, approved_directories={"runs"}, require_exists=True)
    if (
        selected.is_symlink()
        or not selected.is_file()
        or not 0 < selected.stat().st_size <= max_bytes
    ):
        raise FluxReferenceProbeError("probe input is not a bounded regular file")
    data = selected.read_bytes()
    header = read_encoded_image_header(data, max_image_pixels=max_pixels)
    if (
        header.media_type != "image/png"
        or min(header.width, header.height) < 64
        or max(header.width, header.height) > _MAX_PROBE_SIDE
        or header.width % 16
        or header.height % 16
    ):
        raise FluxReferenceProbeError("probe input must be a bounded RGB PNG canvas")
    with Image.open(io.BytesIO(data)) as opened:
        if opened.mode != "RGB":
            raise FluxReferenceProbeError("probe input must be RGB")
        opened.load()
    return {
        "path": str(selected),
        "sha256": _digest(data),
        "width": header.width,
        "height": header.height,
        "bytes": len(data),
    }


def _read_image(root: Path, entry: dict[str, Any]) -> Image.Image:
    path = resolve_project_path(
        root, entry["path"], approved_directories={"runs"}, require_exists=True
    )
    if path.is_symlink() or not path.is_file() or path.stat().st_size != entry["bytes"]:
        raise FluxReferenceProbeError("probe input changed before inference")
    data = path.read_bytes()
    if _digest(data) != entry["sha256"]:
        raise FluxReferenceProbeError("probe input digest changed before inference")
    with Image.open(io.BytesIO(data)) as opened:
        opened.load()
        if opened.mode != "RGB" or opened.size != (entry["width"], entry["height"]):
            raise FluxReferenceProbeError("probe input geometry changed before inference")
        return opened.copy()


def _child(launch_path: Path, parent_pid: int) -> int:
    if sys.platform != "win32" or parent_pid < 1:
        return 2
    backend: Flux2KleinNativeMaskBackend | None = None
    output: Path | None = None
    launch: dict[str, Any] = {}
    try:
        if launch_path.stat().st_size > 4 << 20:
            raise FluxReferenceProbeError("probe launch exceeds its protocol bound")
        launch = cast(
            dict[str, Any], loads_bounded(launch_path.read_bytes(), max_depth=MAX_STORED_JSON_DEPTH)
        )
        root = resolve_project_root(Path(launch["root"]))
        if (
            Path(sys.prefix).resolve() != (root / ".venv").resolve()
            or sys.prefix == sys.base_prefix
        ):
            raise FluxReferenceProbeError("probe child is outside the project environment")
        if resolve_project_path(
            root, launch_path, approved_directories={"runs"}, require_exists=True
        ) != launch_path.resolve(strict=True):
            raise FluxReferenceProbeError("probe launch path changed")
        output = resolve_project_path(
            root, launch["output"], approved_directories={"runs"}, require_exists=True
        )
        raw_config = cast(dict[str, Any], launch["backend"])
        raw_config["project_root"] = root
        for key in ("component_snapshot_path", "transformer_gguf_path", "text_encoder_gguf_path"):
            raw_config[key] = Path(raw_config[key])
        config = Flux2BackendConfig(**raw_config)
        if not config.reference_evaluation_enabled:
            raise FluxReferenceProbeError("probe requires the exact FLUX reference adapter")
        initialize_owned_torch_precision((config.allow_tf32,), "flux2_reference_smoke")
        case = cast(str, launch["case"])
        references = cast(tuple[str, ...], tuple(launch["reference_order"]))
        if (case, references) not in _CASES:
            raise FluxReferenceProbeError("probe case is invalid")
        source = _read_image(root, cast(dict[str, Any], launch["source"]))
        reference_entries = cast(dict[str, dict[str, Any]], launch["references"])
        if set(reference_entries) != {"a", "b"}:
            raise FluxReferenceProbeError("probe references are incomplete")
        images = tuple(_read_image(root, reference_entries[name]) for name in references)
        mask = Image.new("L", source.size, 255)
        backend = Flux2KleinNativeMaskBackend(config)
        started = time.monotonic()
        (candidate,) = backend.infer_raw_batch(
            (
                Flux2RawInferenceItem(
                    prompt=cast(str, launch["prompt"]),
                    source=source,
                    mask=mask,
                    seed=cast(int, launch["seed"]),
                    references=images,
                ),
            )
        )
        elapsed = time.monotonic() - started
        if candidate.size != source.size:
            raise FluxReferenceProbeError("probe output canvas changed")
        buffer = io.BytesIO()
        candidate.save(buffer, format="PNG", optimize=False)
        data = buffer.getvalue()
        if not 0 < len(data) <= config.max_output_bytes:
            raise FluxReferenceProbeError("probe output exceeded its configured bound")
        _write_new_bytes(output / f"candidate-{case}.png", data)
        backend.unload()
        backend = None
        _write_new_json(
            output / f"child-{case}.json",
            {
                "schema_version": "0.1",
                "case": case,
                "reference_order": references,
                "reference_sha256s": [reference_entries[name]["sha256"] for name in references],
                "raw_output_sha256": _digest(data),
                "raw_output_bytes": len(data),
                "width": candidate.width,
                "height": candidate.height,
                "elapsed_seconds": elapsed,
                "single_native_call": True,
                "unloaded": True,
                "production_capability_minted": False,
            },
        )
        return 0
    except BaseException as error:
        if output is not None:
            with suppress(Exception):
                _write_new_json(
                    output / f"child-{launch.get('case', 'unknown')}-failure.json",
                    {
                        "schema_version": "0.1",
                        "passed": False,
                        "error_type": type(error).__name__[:128],
                        "error_code": getattr(error, "code", "child_runtime_failure"),
                        "exception_message_recorded": False,
                    },
                )
        return 1
    finally:
        if backend is not None:
            with suppress(Exception):
                backend.unload()


def _run_case(
    root: Path,
    output: Path,
    case: str,
    launch: dict[str, Any],
    process: Any,
    backend: Flux2BackendConfig,
    baseline: Any,
    misses: MissedSamples,
) -> dict[str, Any]:
    launch_path = output / f"launch-{case}.json"
    _write_new_json(launch_path, launch)
    job: WindowsJob | None = None
    child: WindowsOwnedProcess | None = None
    peak_rss = 0
    peak_gpu = baseline.memory_used_mib
    samples = 0
    log_path = output / f"child-{case}.log"
    completed: dict[str, Any] | None = None
    try:
        if sys.platform != "win32":
            raise FluxReferenceProbeError("Linux GPU child ownership is not qualified")
        job = WindowsJob()
        with log_path.open("xb") as log:
            child = job.spawn_project_python(
                project_root=root,
                argv=[
                    str(project_editor_python(root)),
                    "-m",
                    "image_correction.flux2_reference_smoke",
                    "--child",
                    "--parent-pid",
                    str(os.getpid()),
                    "--launch",
                    str(launch_path),
                ],
                cwd=root,
                env=project_editor_environment(process),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
                cleanup_timeout_seconds=process.shutdown_seconds + process.kill_seconds,
            )
            deadline = time.monotonic() + process.request_timeout_seconds
            while child.poll() is None:
                if time.monotonic() >= deadline:
                    raise FluxReferenceProbeError("probe child exceeded configured deadline")
                owned = job.process_ids()
                rss = _process_tree_rss_bytes(owned)
                if rss is not None:
                    peak_rss = max(peak_rss, rss)
                    if rss > backend.ram_budget_bytes:
                        raise FluxReferenceProbeError("probe child exceeded configured RAM budget")
                gpu = sample_or_miss(lambda: _gpu_sample(backend), misses, Flux2QualificationError)
                if gpu is not None:
                    peak_gpu = max(peak_gpu, gpu.memory_used_mib)
                    # The board may hold the streaming budget plus the reserve (pre-B3 total).
                    assert backend.vram_budget_bytes is not None
                    if (gpu.memory_used_mib - baseline.memory_used_mib) * (1 << 20) > (
                        backend.vram_budget_bytes + backend.vram_reserve_bytes
                    ):
                        raise FluxReferenceProbeError("probe child exceeded configured VRAM budget")
                    samples += 1
                time.sleep(_POLL_SECONDS)
            if child.wait(timeout=bounded_wait(process.kill_seconds)) != 0:
                raise FluxReferenceProbeError(f"probe child failed in case {case}")
        child_report = loads_bounded(
            (output / f"child-{case}.json").read_bytes(), max_depth=MAX_STORED_JSON_DEPTH
        )
        image_path = output / f"candidate-{case}.png"
        data = image_path.read_bytes()
        if _digest(data) != child_report["raw_output_sha256"]:
            raise FluxReferenceProbeError("probe output digest mismatch")
        # The case child is the only phase visible here: it reports once, after its inference.
        # One answer from before the model loads therefore passes.
        if samples == 0 or peak_rss == 0:
            raise FluxReferenceProbeError("probe resource sampling was unavailable")
        completed = {
            "case": case,
            "child": child_report,
            "peak_process_tree_rss_bytes": peak_rss,
            "peak_gpu_used_mib": peak_gpu,
            "samples": samples,
        }
    finally:
        _reap_child(child, job, process)
    if completed is None or child is None:
        raise FluxReferenceProbeError("probe child did not complete")
    completed["process_reaped"] = child.poll() is not None
    return completed


def _reap_child(
    child: WindowsOwnedProcess | None,
    job: WindowsJob | None,
    process: Any,
) -> None:
    """Reap an atomically Job-owned Windows child and close every owned handle."""

    failure: BaseException | None = None
    try:
        if child is not None:
            if job is None:
                raise FluxReferenceProbeError("probe child has no owned Windows Job")
            if child.poll() is None:
                job.terminate()
                try:
                    child.wait(timeout=bounded_wait(process.shutdown_seconds))
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=bounded_wait(process.kill_seconds))
            child.wait(timeout=bounded_wait(process.kill_seconds))
    except BaseException as error:
        failure = error
    finally:
        if child is not None:
            try:
                child.close()
            except BaseException as error:
                failure = failure or error
        if job is not None:
            try:
                job.close()
            except BaseException as error:
                failure = failure or error
    if failure is not None:
        raise failure


def _pixel_mae(first: Path, second: Path) -> float:
    with Image.open(first) as image_a, Image.open(second) as image_b:
        difference = ImageChops.difference(image_a.convert("RGB"), image_b.convert("RGB"))
        return float(sum(ImageStat.Stat(difference).mean) / 3)


def _validate_prompt_seed(prompt: str, seed: int, max_prompt_characters: int) -> None:
    if not prompt.strip() or len(prompt) > max_prompt_characters:
        raise FluxReferenceProbeError("probe prompt is outside configured bound")
    if type(seed) is not int or not 0 <= seed <= 0x7FFF_FFFF_FFFF_FFFF:
        raise FluxReferenceProbeError("probe seed is invalid")


def run_probe(args: argparse.Namespace) -> dict[str, Any]:
    if sys.platform != "win32":
        raise FluxReferenceProbeError("Linux GPU child ownership is not qualified")
    if not args.confirm_live:
        raise FluxReferenceProbeError("reference probe requires --confirm-live")
    resolved = load_runtime_settings(args.config, args.project_root)
    misses = MissedSamples(qualification_from_runtime(resolved).max_consecutive_missed_samples)
    root = resolved.project_paths.root
    if Path(sys.prefix).resolve() != (root / ".venv").resolve() or sys.prefix == sys.base_prefix:
        raise FluxReferenceProbeError("probe requires the project .venv")
    route = resolved.settings.editor.services[args.route_id]
    local = resolved.settings.editor.local_for_route(args.route_id)
    soft_rejects_two = (
        local is not None
        and local.reference_overflow_mode == "strict"
        and local.reference_soft_limit < 2
    )
    if (
        local is None
        or local.backend != "flux2_klein_native_mask"
        or local.deployment_mode != "managed_local"
        or local.device != "cuda"
        or not local.reference_evaluation_enabled
        or local.reference_hard_limit < 2
        or soft_rejects_two
        or not route.reference_evaluation_enabled
        or route.production_eligible
        or not route.evaluation_only
        or local.gpu_count != 1
        or local.max_gpu_workers != 1
        or local.gpu_ids is None
        or len(local.gpu_ids) != 1
    ):
        raise FluxReferenceProbeError("probe requires a one-GPU evaluation FLUX reference profile")
    probe_editor = resolved.settings.editor.model_copy(update={"local": local})
    probe_settings = resolved.settings.model_copy(update={"editor": probe_editor})
    probe_resolved = replace(resolved, settings=probe_settings)
    envelope = editor_resource_envelope_from_settings(probe_resolved)
    if envelope.effective_device_vram_bytes is None:
        raise FluxReferenceProbeError("probe GPU envelope is unavailable")
    if (
        local.model_snapshot_path is None
        or local.transformer_gguf_path is None
        or local.text_encoder_gguf_path is None
    ):
        raise FluxReferenceProbeError("probe model package paths are incomplete")
    bundle = verify_flux2_artifact_bundle(
        resolved.project_paths,
        component_snapshot_path=local.model_snapshot_path,
        transformer_gguf_path=local.transformer_gguf_path,
        text_encoder_gguf_path=local.text_encoder_gguf_path,
    )
    backend = replace(
        _backend_config(root, bundle, local),
        reference_evaluation_enabled=True,
        reference_hard_limit=local.reference_hard_limit,
        reference_soft_limit=local.reference_soft_limit,
        reference_overflow_mode=local.reference_overflow_mode,
        max_total_reference_pixels=local.max_total_reference_pixels,
        reference_size_policy=local.reference_size_policy,
    )
    process = _process_config(root, backend, local)
    _validate_prompt_seed(args.prompt, args.seed, backend.max_prompt_characters)
    assert local.max_image_pixels is not None
    inputs = {
        "source": _input_image(root, args.source, local.max_image_bytes, local.max_image_pixels),
        "a": _input_image(root, args.reference_a, local.max_image_bytes, local.max_image_pixels),
        "b": _input_image(root, args.reference_b, local.max_image_bytes, local.max_image_pixels),
    }
    if len({item["sha256"] for item in inputs.values()}) != 3:
        raise FluxReferenceProbeError("probe source and references must be distinct images")
    if (
        inputs["a"]["width"] * inputs["a"]["height"] + inputs["b"]["width"] * inputs["b"]["height"]
        > local.max_total_reference_pixels
    ):
        raise FluxReferenceProbeError("probe references exceed configured pixel budget")
    if sum(item["bytes"] for item in inputs.values()) > local.max_request_body_bytes:
        raise FluxReferenceProbeError("probe input bytes exceed configured body limit")
    output = resolve_project_path(root, args.output_dir, approved_directories={"runs"})
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise FluxReferenceProbeError("probe output directory must be empty")
    raw_backend = asdict(backend)
    raw_backend = {
        key: str(value) if isinstance(value, Path) else value for key, value in raw_backend.items()
    }
    baseline = required_sample(
        lambda: _gpu_sample(backend), misses, Flux2QualificationError, poll_seconds=_POLL_SECONDS
    )
    cases: list[dict[str, Any]] = []
    try:
        for case, order in _CASES:
            launch = {
                "schema_version": "0.1",
                "root": str(root),
                "output": str(output),
                "backend": raw_backend,
                "source": inputs["source"],
                "references": {name: inputs[name] for name in ("a", "b")},
                "case": case,
                "reference_order": order,
                "prompt": args.prompt,
                "seed": args.seed,
            }
            cases.append(_run_case(root, output, case, launch, process, backend, baseline, misses))
            after_case = required_sample(
                lambda: _gpu_sample(backend),
                misses,
                Flux2QualificationError,
                poll_seconds=_POLL_SECONDS,
            )
            deadline = time.monotonic() + process.shutdown_seconds + process.kill_seconds
            while (
                not _resources_returned(
                    baseline,
                    after_case,
                    qualification=qualification_from_runtime(resolved),
                )
                and time.monotonic() < deadline
            ):
                time.sleep(_POLL_SECONDS)
                newer = sample_or_miss(
                    lambda: _gpu_sample(backend), misses, Flux2QualificationError
                )
                after_case = after_case if newer is None else newer
            if (
                not _resources_returned(
                    baseline,
                    after_case,
                    qualification=qualification_from_runtime(resolved),
                )
                or not cases[-1]["process_reaped"]
            ):
                raise FluxReferenceProbeError("probe resources did not return after a case")
        after = required_sample(
            lambda: _gpu_sample(backend),
            misses,
            Flux2QualificationError,
            poll_seconds=_POLL_SECONDS,
        )
        report = {
            "schema_version": "0.1",
            "evidence_type": "gpu_live",
            "test": "flux2_native_mask_ordered_reference_ablation",
            "evaluation_only": True,
            "production_capability_minted": False,
            "source_inclusive_tested_counts": (2, 3),
            "extra_reference_counts": (1, 2),
            "configured_hard_extra_limit_is_provisional": local.reference_hard_limit,
            "model_package_id": local.model_package_id,
            "model_revision": local.artifact_revision,
            "weellm_revision": local.weellm_revision,
            "backend_implementation_sha256": _digest(
                Path(__file__).with_name("flux2_editor.py").read_bytes()
            ),
            "probe_implementation_sha256": _digest(Path(__file__).read_bytes()),
            "profile_sha256": _digest(
                resolve_project_path(
                    root, args.config, approved_directories={"configs"}, require_exists=True
                ).read_bytes()
            ),
            "prompt_sha256": _digest(args.prompt.encode()),
            "seed": args.seed,
            "inputs": inputs,
            "cases": cases,
            "ablation_mae": {
                "a_vs_b": _pixel_mae(output / "candidate-a.png", output / "candidate-b.png"),
                "a_vs_a_b": _pixel_mae(output / "candidate-a.png", output / "candidate-a_b.png"),
                "b_vs_a_b": _pixel_mae(output / "candidate-b.png", output / "candidate-a_b.png"),
            },
            "baseline_gpu": baseline.model_dump(mode="json"),
            "after_gpu": after.model_dump(mode="json"),
            "peak_gpu_used_mib": max(item["peak_gpu_used_mib"] for item in cases),
            "peak_process_tree_rss_bytes": max(
                item["peak_process_tree_rss_bytes"] for item in cases
            ),
            "resource_returned": _resources_returned(
                baseline,
                after,
                qualification=qualification_from_runtime(resolved),
            ),
            "missed_gpu_samples": misses.total,
            "all_children_reaped": all(item["process_reaped"] for item in cases),
            "cloud_called": False,
            "credential_loaded": False,
            "visual_quality_review": "pending",
        }
        _write_new_json(output / "flux2-multiref-live.json", report)
        return report
    except BaseException as error:
        with suppress(Exception):
            # A sampler that does not answer here must not cost the record of the failure.
            failure_gpu = None
            with suppress(Flux2QualificationError):
                failure_gpu = _gpu_sample(backend)
            _write_new_json(
                output / "flux2-multiref-live-failure.json",
                {
                    "schema_version": "0.1",
                    "passed": False,
                    "error_type": type(error).__name__[:128],
                    "error_code": getattr(error, "code", "probe_failed"),
                    "failure_cause": failure_cause(error),
                    "completed_cases": [item["case"] for item in cases],
                    "missed_gpu_samples": misses.total,
                    "after_gpu": None
                    if failure_gpu is None
                    else failure_gpu.model_dump(mode="json"),
                    "resource_returned": failure_gpu is not None
                    and _resources_returned(
                        baseline,
                        failure_gpu,
                        qualification=qualification_from_runtime(resolved),
                    ),
                    "production_capability_minted": False,
                },
            )
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", action="store_true")
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--launch", type=Path)
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--route-id")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--reference-a", type=Path)
    parser.add_argument("--reference-b", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--prompt")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--confirm-live", action="store_true")
    args = parser.parse_args()
    if args.child:
        if args.parent_pid is None or args.launch is None:
            return 2
        if (refused := child_origin_refusal()) is not None:
            return refused
        return _child(args.launch, args.parent_pid)
    if any(
        getattr(args, name) is None
        for name in (
            "project_root",
            "config",
            "route_id",
            "source",
            "reference_a",
            "reference_b",
            "output_dir",
            "prompt",
            "seed",
        )
    ):
        parser.error("the parent probe requires all project, input and inference arguments")
    try:
        report = run_probe(args)
    except BaseException as error:
        print(json.dumps({"status": "failed", "error_type": type(error).__name__}))
        return 1
    print(
        json.dumps(
            {
                "status": "completed",
                "extra_reference_counts": report["extra_reference_counts"],
                "production_capability_minted": False,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
