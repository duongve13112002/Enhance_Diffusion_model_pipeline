"""R3-PHASE-A0 item d: one FLUX.2 Klein edit at about 1.72 Mpx (first 1312x1312, then the
PM-chosen equal-pixel 1536x1120 canvas) inside a cold model-swap cycle (8 GB).

Stages, one heavy model at a time, sampled every ``--sample-seconds`` (board VRAM,
temperature, host RAM in use):

1. ``vlm_plan``: the production planner (managed local VLM, ``allow_cloud=False``) plans the
   edit prompt with the padded SOURCE attached; the runtime starts the VLM on demand and
   ``aclose`` stops it (cold load and unload are inside the stage).
2. ``flux_edit``: ``image_correction flux2-live-qualification`` on the padded source, as a
   child process with a recorded PID. The editor evidence bound in the profiles is stale at
   this HEAD (``check_evidence_composition`` fails for every listener), so ``editor-serve``
   cannot start; the qualification CLI is the project path that runs the FLUX backend
   without bound evidence. Its report stays under ``runs/`` and is never bound.
3. ``vlm_reload``: the same planner call again (cold reload after FLUX unloaded).

The source is a copy shrunk to fit ``--canvas`` (only if larger) and edge-padded to it; the
original file is hashed before and after and never written. ``--reference-long-side`` is
recorded only: this route has ``reference_hard_limit 0``, so no reference image is sent
(decision 349 field unbuilt).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import GpuSampler, PromptCase, load_json, require_inside, sha256_file


def fit_size(width: int, height: int, canvas: tuple[int, int]) -> tuple[int, int]:
    """Largest aspect-preserving size inside ``canvas``; shrink only, never enlarge."""

    if min(width, height, *canvas) < 1:
        raise ValueError("sizes must be positive")
    scale = min(canvas[0] / width, canvas[1] / height, 1.0)
    return max(1, int(width * scale)), max(1, int(height * scale))


def pad_box(width: int, height: int, canvas: tuple[int, int]) -> tuple[int, int, int, int]:
    """Left, top, right, bottom edge padding that centres the image on ``canvas``."""

    if width > canvas[0] or height > canvas[1] or min(width, height, *canvas) < 1:
        raise ValueError("pad canvas must be at least the image size")
    left = (canvas[0] - width) // 2
    top = (canvas[1] - height) // 2
    return left, top, canvas[0] - width - left, canvas[1] - height - top


def fit_and_pad(source: Path, destination: Path, canvas: tuple[int, int]) -> dict[str, object]:
    """Write a copy shrunk to fit ``canvas`` (Lanczos, only if larger) and edge-padded to it;
    refuse to overwrite anything."""

    import numpy as np
    from PIL import Image

    if destination.exists():
        raise FileExistsError(destination)
    before = sha256_file(source)
    with Image.open(source) as opened:
        image = opened.convert("RGB")
    width, height = image.size
    fitted = fit_size(width, height, canvas)
    if fitted != image.size:
        image = image.resize(fitted, Image.Resampling.LANCZOS)
    left, top, right, bottom = pad_box(*fitted, canvas)
    padded = np.pad(np.asarray(image), ((top, bottom), (left, right), (0, 0)), mode="edge")
    Image.fromarray(padded).save(destination, format="PNG")
    if sha256_file(source) != before:
        raise RuntimeError("the original source changed")
    return {
        "original": str(source),
        "original_sha256": before,
        "original_size": [width, height],
        "fitted_size": list(fitted),
        "resample": "lanczos" if fitted != (width, height) else None,
        "padded": str(destination),
        "padded_sha256": sha256_file(destination),
        "padded_size": list(canvas),
        "padding_ltrb": [left, top, right, bottom],
        "mode": "edge",
    }


class Timeline:
    """Board VRAM / temperature (``nvidia-smi``) and host RAM in use, with stage marks."""

    def __init__(self, interval: float) -> None:
        import psutil

        self._psutil = psutil
        self._gpu = GpuSampler(interval)
        self._interval = interval
        self.samples: list[dict[str, float]] = []
        self.marks: list[tuple[str, str, float]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="timeline", daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            row: dict[str, float] = {"t": time.monotonic()}
            gpu = self._gpu.sample_once()
            if gpu is not None:
                row.update(gpu)
            row["ram_used_mib"] = self._psutil.virtual_memory().used / 2**20
            self.samples.append(row)
            self._stop.wait(self._interval)

    def mark(self, stage: str, edge: str) -> None:
        self.marks.append((stage, edge, time.monotonic()))

    def __enter__(self) -> Timeline:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=15)

    def stage_summary(self, stage: str) -> dict[str, object]:
        begin = next(t for name, edge, t in self.marks if name == stage and edge == "begin")
        end = next(t for name, edge, t in self.marks if name == stage and edge == "end")
        window = [row for row in self.samples if begin <= row["t"] <= end]
        vram = [row["memory_used_mib"] for row in window if "memory_used_mib" in row]
        ram = [row["ram_used_mib"] for row in window]
        temperature = [row["temperature_c"] for row in window if "temperature_c" in row]
        return {
            "wall_seconds": round(end - begin, 3),
            "samples": len(window),
            "peak_vram_mib": max(vram, default=None),
            "peak_ram_used_mib": round(max(ram), 1) if ram else None,
            "start_ram_used_mib": round(ram[0], 1) if ram else None,
            "peak_temperature_c": max(temperature, default=None),
            "end_vram_mib": vram[-1] if vram else None,
        }


async def planner_stage(
    resolved, case: PromptCase, root: Path, source: Path, request_id: str
) -> dict[str, object]:
    from planner_only import describe, plan_case

    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings

    runtime = requirement_audit_runtime_from_settings(resolved)
    begin = time.perf_counter()
    try:
        padded_case = PromptCase(
            case.case_id, case.flow, case.text, source.relative_to(root).as_posix()
        )
        ledger = await plan_case(runtime, padded_case, root, request_id, False)
        result = describe(ledger)
        call_seconds = time.perf_counter() - begin
    finally:
        await runtime.aclose()
    return {
        "call_seconds": round(call_seconds, 3),
        "close_seconds": round(time.perf_counter() - begin - call_seconds, 3),
        "trusted": result["trusted"],
        "requirement_count": result["requirement_count"],
        "ledger_status": result["ledger_status"],
    }


def flux_stage(
    args: argparse.Namespace, root: Path, source: Path, output: Path, prompt: str
) -> dict[str, object]:
    from image_correction.process_origin import child_origin_environment

    command = [
        sys.executable,
        "-B",
        "-m",
        "image_correction",
        "flux2-live-qualification",
        "--project-root",
        str(root),
        "--config",
        str(args.profile),
        "--route-id",
        args.flux_route_id,
        "--source-image",
        str(source.relative_to(root)),
        "--prompt",
        prompt,
        "--output-dir",
        str(output.relative_to(root)),
        "--confirm-live",
    ]
    log = output.parent / "flux-cli.log"
    with log.open("wb") as handle:
        # The child imports this process's package root, never another installed tree.
        child = subprocess.Popen(
            command,
            cwd=root,
            env={**os.environ, **child_origin_environment()},
            stdout=handle,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # decision 756; 0 off Windows
        )
        print("flux child pid", child.pid, flush=True)
        try:
            exit_code = child.wait(timeout=args.flux_timeout_seconds)
        except subprocess.TimeoutExpired:
            child.terminate()  # our own child, by handle (its PID is recorded above)
            try:
                exit_code = child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                child.kill()
                exit_code = child.wait(timeout=30)
            exit_code = f"timeout ({exit_code})"
    result: dict[str, object] = {"pid": child.pid, "exit": exit_code, "command": command[2:]}
    report_path = output / "flux2-qualification.json"
    if report_path.is_file():
        report = load_json(report_path)
        assert isinstance(report, dict)
        result["report_sha256"] = sha256_file(report_path)
        result["report"] = {
            key: report.get(key)
            for key in (
                "passed",
                "peak_gpu_used_mib",
                "child_peak_rss_bytes",
                "baseline_gpu",
                "after_gpu",
                "process_reaped",
                "resource_returned",
                "source_width",
                "source_height",
                "source_sha256",
                "implementation_sha256",
                "production_capability_minted",
            )
        }
        result["cases"] = [
            {
                key: case.get(key)
                for key in (
                    "name",
                    "width",
                    "height",
                    "elapsed_seconds",
                    "output_sha256",
                    "outside_mask_mae",
                    "inside_mask_mae",
                )
            }
            for case in report.get("cases", [])
        ]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--canvas", type=int, nargs=2, metavar=("WIDTH", "HEIGHT"), required=True)
    parser.add_argument("--flux-route-id", required=True)
    parser.add_argument("--flux-timeout-seconds", type=float, required=True)
    parser.add_argument("--reference-long-side", type=int, required=True)
    parser.add_argument("--sample-seconds", type=float, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if (
        min(*args.canvas, args.reference_long_side) < 1
        or min(args.flux_timeout_seconds, args.sample_seconds) <= 0
    ):
        parser.error("sizes, timeout and sample interval must be positive")

    root = args.project_root.resolve(strict=True)
    data_root = require_inside(root, args.data_root)
    out = require_inside(root, args.out)
    out.mkdir(parents=True, exist_ok=False)

    from common import load_prompt_set

    import image_correction
    from image_correction.config import load_runtime_settings
    from image_correction.vlm_arm import vlm_arm_from_settings

    resolved = load_runtime_settings(require_inside(root, args.profile), root)
    cases = {case.case_id: case for case in load_prompt_set(data_root)}
    case = cases[args.case_id]
    if case.flow != "edit" or case.source_image is None:
        raise SystemExit("item d needs an edit case with a source image")
    # The padded copy lives under runs/ (the qualification CLI accepts only runs/ sources);
    # the planner reads the same file, resolved against the project root.
    padded = out / "source-pad.png"
    summary: dict[str, object] = {
        "label": "capacity measurement, not a qualification; evidence is never bound",
        "image_correction": str(Path(image_correction.__file__).resolve()),
        "profile": str(args.profile),
        "profile_sha256": sha256_file(require_inside(root, args.profile)),
        # Decision 412: the VLM arm and role-to-provider table of the profile that ran.
        "vlm_arm": vlm_arm_from_settings(resolved.settings).as_record(),
        "case_id": case.case_id,
        "prompt": case.text,
        "reference_long_side": args.reference_long_side,
        "reference_note": "not exercised: route reference_hard_limit 0, no reference image",
        "source": fit_and_pad(data_root / case.source_image, padded, tuple(args.canvas)),
    }
    stages: dict[str, object] = {}
    timeline = Timeline(args.sample_seconds)
    summary["gpu_before"] = GpuSampler(args.sample_seconds).sample_once()
    try:
        with timeline:
            time.sleep(args.sample_seconds * 2)  # baseline samples
            for stage, run in (
                (
                    "vlm_plan",
                    lambda: asyncio.run(
                        planner_stage(resolved, case, root, padded, f"a0d-plan-{out.name}")
                    ),
                ),
                ("flux_edit", lambda: flux_stage(args, root, padded, out / "flux", case.text)),
                (
                    "vlm_reload",
                    lambda: asyncio.run(
                        planner_stage(resolved, case, root, padded, f"a0d-reload-{out.name}")
                    ),
                ),
            ):
                timeline.mark(stage, "begin")
                try:
                    stages[stage] = {"result": run()}
                except Exception as error:  # recorded; later stages still need a clean state
                    stages[stage] = {"error": f"{type(error).__name__}: {error}"[:600]}
                timeline.mark(stage, "end")
                stages[stage].update(timeline.stage_summary(stage))  # type: ignore[union-attr]
                print(stage, json.dumps(stages[stage], default=str)[:400], flush=True)
                if "error" in stages[stage] and stage == "vlm_plan":  # type: ignore[operator]
                    break
            time.sleep(args.sample_seconds * 2)
    finally:
        summary["stages"] = stages
        summary["gpu_after"] = GpuSampler(args.sample_seconds).sample_once()
        summary["samples"] = len(timeline.samples)
        (out / "timeline.json").write_text(
            json.dumps({"marks": timeline.marks, "samples": timeline.samples}),
            encoding="utf-8",
            newline="\n",
        )
        (out / "summary.json").write_text(
            json.dumps(summary, indent=1, ensure_ascii=False, default=str),
            encoding="utf-8",
            newline="\n",
        )
    print(
        json.dumps(
            {k: v for k, v in summary.items() if k != "stages"}, ensure_ascii=False, default=str
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
