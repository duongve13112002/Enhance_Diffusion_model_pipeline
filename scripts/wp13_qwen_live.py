"""Run bounded, Qwen-only WP13 planner comparisons through the managed runtime."""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.config import load_profile_yaml, load_runtime_settings
from image_correction.gpu_preflight import (
    RunBinding,
    add_preflight_argument,
    enforce_preflight,
    runtime_gpu_ids,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.prompt_segments import segment_prompt
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_planner import (
    PLANNER_PROMPT_REVISION,
    PlannerImage,
    RequirementPlanningInvocation,
)
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from image_correction.safe_artifact_io import read_at_most
from image_correction.vlm_arm import vlm_arm_from_settings

ROOT = Path(__file__).resolve().parents[1]
HELDOUT_SHA256 = "2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef"
HELDOUT_NAME = "planner_heldout_wp13.json"
# Artifact-bound held-out identity and non-renewable accounting namespace, not run choices.
HELDOUT_REGISTRY = "runs/wp13/heldout-registry.json"  # Fixed one-use safety boundary.


class RunnerError(RuntimeError):
    """The comparison cannot run without violating its evidence or provider gate."""


class SyntheticSource(BaseModel):
    """An explicitly selected synthetic input; never a missing-image fallback."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    fill: tuple[StrictInt, StrictInt, StrictInt]


class RunPlan(BaseModel):
    """Every mutable dataset, source and time/resource choice of the comparison."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["wp13-run-plan/1"]
    base_profile: StrictStr = Field(min_length=1)
    cases: StrictStr = Field(min_length=1)
    case_schema: StrictStr = Field(min_length=1)
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_input_bytes: StrictInt = Field(gt=0)
    max_source_pixels: StrictInt = Field(gt=0)
    max_planner_attempts: StrictInt = Field(gt=0)
    gpu_probe_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    synthetic_source: SyntheticSource | None

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        source = self.synthetic_source
        if source is not None and (
            source.width * source.height > self.max_source_pixels
            or any(channel < 0 or channel > 255 for channel in source.fill)
        ):
            raise ValueError("synthetic source violates its pixel budget or RGB wire range")
        return self


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RunnerError("duplicate JSON key")
        result[key] = value
    return result


def _read_bytes(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        raw = read_at_most(handle, limit + 1)
    if len(raw) > limit:
        raise RunnerError("input exceeds its configured byte limit")
    return raw


def _read_json(path: Path, limit: int) -> Any:
    return loads_bounded(
        _read_bytes(path, limit), max_depth=MAX_STORED_JSON_DEPTH, object_pairs_hook=_unique_keys
    )


def load_run_plan(value: str) -> tuple[RunPlan, str]:
    path = _inside(value, ("configs",))
    # Protocol-bound bootstrap parser limit for a small run-plan document, not case/image data.
    raw = _read_bytes(path, 1_048_576)
    plan = RunPlan.model_validate(
        loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH, object_pairs_hook=_unique_keys)
    )
    return plan, _sha(raw)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _inside(value: str, areas: tuple[str, ...]) -> Path:
    path = (ROOT / value).resolve()
    if not path.is_relative_to(ROOT) or ".secrets" in {part.casefold() for part in path.parts}:
        raise RunnerError("path is outside project or in .secrets")
    if not any(path.is_relative_to((ROOT / area).resolve()) for area in areas):
        raise RunnerError(f"path must be under {', '.join(areas)}")
    return path


def _label(value: str) -> str:
    if not 1 <= len(value) <= 48 or not all(
        character.isalnum() or character in "-_" for character in value
    ):
        raise argparse.ArgumentTypeError("label must be 1-48 portable characters")
    return value


def _no_gemini(payload: dict[str, Any]) -> None:
    planner = payload.get("requirement_planner")
    diagnostic = payload.get("vlm_diagnostic")
    vlm = payload.get("vlm")
    roles = vlm.get("roles") if isinstance(vlm, dict) else None
    if (
        not isinstance(planner, dict)
        or not isinstance(roles, dict)
        or planner.get("provider") is None
        or planner.get("provider") != roles.get("planner")
    ):
        raise RunnerError("Qwen planner must use the configured vlm.roles.planner")
    if planner.get("gemini_fallback", {}).get("enabled") is not False:
        raise RunnerError("Gemini planner fallback must be disabled")
    if isinstance(diagnostic, dict) and diagnostic.get("enabled"):
        raise RunnerError("Gemini diagnostic route must be disabled")
    if payload.get("vision", {}).get("deployment_mode") != "managed_local":
        raise RunnerError("the runner requires managed_local llama.cpp vision")


def profile_payload(
    base: dict[str, Any], *, seed: int, label: str, output_root: Path
) -> dict[str, Any]:
    """Create a fresh profile with the existing dev sampling settings."""

    import copy

    payload = copy.deepcopy(base)
    _no_gemini(payload)
    vision = payload["vision"]
    if vision.get("runtime") != "llama_cpp":
        raise RunnerError("the dev managed runtime must be llama_cpp")
    vision["sampling_seed"] = seed
    vision["reasoning_evidence"]["output_directory"] = (
        f"./{output_root.relative_to(ROOT).as_posix()}/{label}/vlm-evidence"
    )
    payload["profile"] = f"wp13-qwen-{label}"
    return payload


def _verify_fresh_profile(
    profile: dict[str, Any], *, label: str, output_root: Path, base_path: str
) -> None:
    base = load_profile_yaml(_inside(base_path, ("configs",)).read_text(encoding="utf-8"))
    if not isinstance(base, dict):
        raise RunnerError("selected base profile must be a mapping")
    seed = profile.get("vision", {}).get("sampling_seed")
    if type(seed) is not int:
        raise RunnerError("fresh profile requires an explicit sampling seed")
    expected = profile_payload(base, seed=seed, label=label, output_root=output_root)
    if profile != expected:
        raise RunnerError("run profile does not match a fresh selected-base derivation")


def command_profile(args: argparse.Namespace) -> int:
    base = _inside(args.base, ("configs",))
    output_root = _inside(args.output_root, ("runs",))
    # The strict loader refuses an empty call limit that a safe load would re-dump as null.
    payload = load_profile_yaml(base.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RunnerError("base profile must be a mapping")
    fresh = profile_payload(payload, seed=args.seed, label=args.label, output_root=output_root)
    target = ROOT / "configs/evaluation" / f"wp13-{args.label}.local.yaml"
    if target.exists():
        raise RunnerError("profile label already exists")
    created = False
    try:
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            created = True
            yaml.safe_dump(fresh, handle, sort_keys=False, allow_unicode=True)
        load_runtime_settings(target.relative_to(ROOT).as_posix(), ROOT)
    except Exception:
        if created:
            target.unlink()
        raise
    print(target.relative_to(ROOT).as_posix())
    return 0


def _gpu_snapshot(timeout_seconds: float) -> dict[str, Any]:
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,memory.used,memory.total",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=True,
        )
        return {"status": "ok", "rows": result.stdout.splitlines()}
    except (OSError, subprocess.SubprocessError) as error:
        return {"status": "unavailable", "error": type(error).__name__}


def _gpu_memory(snapshot: dict[str, Any]) -> dict[str, int]:
    """Parse MiB readings; unavailable or incomplete GPU evidence is fatal."""
    if snapshot.get("status") != "ok":
        raise RunnerError("nvidia-smi GPU evidence is unavailable")
    readings: dict[str, int] = {}
    try:
        for row in csv.reader(snapshot["rows"]):
            index, _name, used, total = (part.strip() for part in row)
            if not used.endswith(" MiB") or not total.endswith(" MiB"):
                raise ValueError("unexpected GPU memory units")
            used_mib, total_mib = int(used[:-4]), int(total[:-4])
            if not index.isdecimal() or index in readings or not 0 <= used_mib <= total_mib:
                raise ValueError("invalid GPU reading")
            readings[index] = used_mib
    except (KeyError, TypeError, ValueError, csv.Error) as error:
        raise RunnerError("nvidia-smi GPU evidence is malformed") from error
    if not readings:
        raise RunnerError("nvidia-smi GPU evidence is empty")
    return readings


def _gpu_cleanup(before: dict[str, Any], after: dict[str, Any], tolerance: int) -> dict[str, Any]:
    baseline, final = _gpu_memory(before), _gpu_memory(after)
    if baseline.keys() != final.keys():
        raise RunnerError("GPU topology changed during run")
    deltas = {index: final[index] - baseline[index] for index in baseline}
    return {
        "status": "passed" if all(delta <= tolerance for delta in deltas.values()) else "failed",
        "tolerance_mib": tolerance,
        "delta_mib_by_gpu": deltas,
    }


def _cases(path: Path, *, schema: str, max_bytes: int) -> tuple[list[dict[str, Any]], bool]:
    with path.open("rb") as handle:
        raw = read_at_most(handle, max_bytes + 1)
    if len(raw) > max_bytes:
        raise RunnerError("case input exceeds its configured byte limit")
    digest = _sha(raw)
    if path.name == HELDOUT_NAME and digest != HELDOUT_SHA256:
        raise RunnerError("held-out fixture SHA-256 changed")
    document = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH, object_pairs_hook=_unique_keys)
    if not isinstance(document, dict) or document.get("schema") != schema:
        raise RunnerError("case fixture schema differs from the run plan")
    cases = document.get("cases")
    if not isinstance(cases, list) or not cases:
        raise RunnerError("case fixture is empty")
    if len({case.get("id") for case in cases}) != len(cases):
        raise RunnerError("case ids must be unique")
    if any(
        case.get("evaluation_path") not in {"qwen_path", "deterministic_path"} for case in cases
    ):
        raise RunnerError("invalid case evaluation path")
    return cases, digest == HELDOUT_SHA256


def _reserve_heldout(fixture_sha256: str, output: Path) -> None:
    """Consume a revision before live work, independently of its output directory."""
    if fixture_sha256 != HELDOUT_SHA256:
        raise RunnerError("held-out fixture SHA-256 changed")
    registry = _inside(HELDOUT_REGISTRY, ("runs",))
    lock = _inside(HELDOUT_REGISTRY + ".lock", ("runs",))
    staging = _inside(HELDOUT_REGISTRY + ".tmp", ("runs",))
    registry.parent.mkdir(parents=True, exist_ok=True)
    try:
        guard = lock.open("x", encoding="utf-8")
    except FileExistsError as error:
        raise RunnerError(
            "held-out registry locked; interrupted reservations require review"
        ) from error
    try:
        with guard:
            records = json.loads(registry.read_text(encoding="utf-8")) if registry.exists() else {}
            if not isinstance(records, dict) or any(
                not isinstance(hashes, dict) or not hashes for hashes in records.values()
            ):
                raise RunnerError("invalid held-out registry")
            if PLANNER_PROMPT_REVISION in records:
                raise RunnerError("held-out fixture already invoked for this revision")
            records[PLANNER_PROMPT_REVISION] = {
                fixture_sha256: {"output": output.relative_to(ROOT).as_posix()}
            }
            with staging.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(records, indent=2) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(staging, registry)
    finally:
        lock.unlink()


def _source_image(case: dict[str, Any], plan: RunPlan) -> PlannerImage:
    if "source" in case:
        source = _inside(case["source"], ("runs", "outputs"))
        with source.open("rb") as handle:
            data = read_at_most(handle, plan.max_input_bytes + 1)
        if len(data) > plan.max_input_bytes:
            raise RunnerError("source exceeds its configured byte limit")
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            image_format = image.format
        media_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get(
            image_format
        )
        if media_type is None:
            raise RunnerError("source image format is unsupported")
    else:
        synthetic = plan.synthetic_source
        if synthetic is None:
            raise RunnerError("case needs a source image or an explicit synthetic source plan")
        buffer = io.BytesIO()
        width, height = synthetic.width, synthetic.height
        Image.new("RGB", (width, height), synthetic.fill).save(buffer, format="PNG")
        data, media_type = buffer.getvalue(), "image/png"
    if width * height > plan.max_source_pixels or len(data) > plan.max_input_bytes:
        raise RunnerError("source exceeds its configured pixel or byte budget")
    return PlannerImage(
        image_id=f"wp13-{case['id']}-source",
        sha256=_sha(data),
        media_type=media_type,
        width=width,
        height=height,
        data=data,
    )


def _invocation(
    case: dict[str, Any], plan: RunPlan
) -> tuple[RequirementPlanningInvocation, tuple[Any, ...]]:
    original = build_prompt_envelope(
        prompt_id=f"wp13-{case['id']}-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=case["prompt"],
        declared_format=PromptFormat(case["format"]),
    )
    return RequirementPlanningInvocation(
        request_id=f"wp13-{case['id']}",
        allow_cloud=False,
        original_prompt=original,
        # The live planner measurement has no job kind (decision 561): the fold stays off.
        edit_instruction=False,
        source_image=_source_image(case, plan),
    ), segment_prompt(original)


def _record(
    case: dict[str, Any], ledger: Any, segments: tuple[Any, ...], limit: int, max_attempts: int
) -> dict[str, Any]:
    requirements = []
    for requirement in ledger.requirements:
        source = requirement.source
        matches = [
            segment
            for segment in segments
            if segment.start <= source.start < source.end <= segment.end
        ]
        if len(matches) != 1:
            raise RunnerError("ledger source span does not identify one prompt segment")
        requirements.append(
            {
                "id": requirement.id,
                "kind": requirement.kind.value,
                "excerpt": source.excerpt,
                "segment_index": matches[0].index,
                "start": source.start,
                "end": source.end,
                "depends_on": list(requirement.depends_on),
                **(
                    {"binding_evidence": requirement.binding_evidence}
                    if requirement.binding_evidence is not None
                    else {}
                ),
                # F-REMOVAL: recorded only when the planner flagged the negative item, so runs
                # that never flag keep their rows unchanged.
                **({"requested_edit": True} if requirement.requested_edit else {}),
            }
        )
    attempts = [attempt.model_dump(mode="json") for attempt in ledger.planner_attempts]
    if len(attempts) > max_attempts or any(
        attempt["attempt"] not in {"normal", "repair", "reevaluation"} for attempt in attempts
    ):
        raise RunnerError("planner exceeded its configured attempt bound")
    evaluation_path = case.get("evaluation_path")
    if evaluation_path not in {"qwen_path", "deterministic_path"}:
        raise RunnerError("invalid case evaluation path")
    complete_without_qwen = ledger.status.value == "complete" and not attempts
    return {
        "id": case["id"],
        **(
            {"planner_payload_version": ledger.planner_payload_version}
            if ledger.planner_payload_version is not None
            else {}
        ),
        "evaluation_path": evaluation_path,
        "qwen_call_count": len(attempts),
        "complete_without_qwen": complete_without_qwen,
        "path_check": (
            "unexpected_no_qwen"
            if complete_without_qwen and evaluation_path == "qwen_path"
            else "expected_deterministic"
            if complete_without_qwen
            else "qwen_called"
            if attempts
            else "no_complete_result"
        ),
        "ledger_status": ledger.status.value,
        "issue_codes": [
            diagnostic.code.removeprefix("planner_") for diagnostic in ledger.diagnostics
        ],
        "repair_used": any(attempt["attempt"] != "normal" for attempt in attempts),
        "max_atomic_excerpt_units": limit,
        "requirements": requirements,
        "segments": [
            {
                "index": segment.index,
                "start": segment.start,
                "end": segment.end,
                "locator": segment.locator,
                "text": segment.text,
            }
            for segment in segments
        ],
        "planner_attempts": attempts,
    }


async def _plan(runtime: Any, invocation: RequirementPlanningInvocation, timeout: float) -> Any:
    async with runtime:
        return await asyncio.wait_for(runtime.planner.plan(invocation), timeout=timeout)


def command_run(args: argparse.Namespace) -> int:
    if not args.confirm_live:
        raise RunnerError("run requires --confirm-live")
    tolerance = args.gpu_memory_tolerance_mib
    if type(tolerance) is not int or tolerance < 0:
        raise RunnerError("GPU memory tolerance must be a nonnegative integer MiB value")
    config = _inside(args.config, ("configs/evaluation",))
    expected = (ROOT / "configs/evaluation" / f"wp13-{args.label}.local.yaml").resolve()
    if config != expected:
        raise RunnerError("config must be the fresh profile for this label")
    run_plan, plan_sha256 = load_run_plan(args.run_plan)
    cases_path = _inside(run_plan.cases, ("tests/fixtures", "configs/evaluation", "runs"))
    output_root = _inside(args.output_root, ("runs",))
    cases, heldout = _cases(
        cases_path, schema=run_plan.case_schema, max_bytes=run_plan.max_input_bytes
    )
    # Step 1 of every GPU run (decision 337(2)): before any model load.
    refused = enforce_preflight(
        ROOT,
        args.preflight_profile,
        RunBinding(
            "wp13_qwen_live",
            (config.relative_to(ROOT).as_posix(),),
            ((output_root / args.label).relative_to(ROOT).as_posix(),),
            groups=("vlm_qwen_gguf",),
            gpu_ids=runtime_gpu_ids(
                ROOT, (config.relative_to(ROOT).as_posix(),), ("vlm_qwen_gguf",)
            ),
        ),
    )
    if refused is not None:
        return refused
    resolved = load_runtime_settings(config.relative_to(ROOT).as_posix(), ROOT)
    settings = resolved.settings
    profile = load_profile_yaml(config.read_text(encoding="utf-8"))
    _no_gemini(profile)
    _verify_fresh_profile(
        profile, label=args.label, output_root=output_root, base_path=run_plan.base_profile
    )
    vision, planner = settings.require_vision(), settings.requirement_planner
    if (
        planner is None
        or vision.deployment_mode != "managed_local"
        or vision.runtime != "llama_cpp"
    ):
        raise RunnerError("managed Qwen planner profile required")
    if planner.gemini_fallback.enabled or (
        settings.vlm_diagnostic and settings.vlm_diagnostic.enabled
    ):
        raise RunnerError("Gemini route must be disabled")
    timeout = min(planner.request_timeout_seconds, run_plan.request_timeout_seconds)
    if timeout <= 0:
        raise RunnerError("planner timeout must be positive")
    output = output_root / args.label
    if output.exists():
        raise RunnerError("run label already exists")
    if heldout:
        _reserve_heldout(_sha(cases_path.read_bytes()), output)
    before = _gpu_snapshot(run_plan.gpu_probe_timeout_seconds)
    output.mkdir(parents=True)
    result: dict[str, Any] = {"schema": "planner-run-wp13-v1", "cases": []}
    manifest: dict[str, Any] = {
        "schema": "wp13-qwen-run-v1",
        "status": "running",
        "evidence_class": "gpu_live",
        "heldout": heldout,
        "revision": PLANNER_PROMPT_REVISION,
        "case_sha256": _sha(cases_path.read_bytes()),
        "run_plan_sha256": plan_sha256,
        "run_plan": run_plan.model_dump(mode="json"),
        "profile_sha256": _sha(config.read_bytes()),
        # Decision 412: the VLM arm and role-to-provider table of the profile that ran.
        "vlm_arm": vlm_arm_from_settings(settings).as_record(),
        "planner_source_sha256": _sha(
            (ROOT / "src/image_correction/requirement_planner.py").read_bytes()
        ),
        "model": vision.model_alias,
        "gguf_sha256": vision.gguf_sha256,
        "mmproj_sha256": vision.mmproj_sha256,
        "runtime": vision.runtime,
        "runtime_release": vision.runtime_release,
        "runtime_revision": vision.runtime_revision,
        "seed": vision.request_parameters("planner").seed,
        "timeout_seconds": timeout,
        "gpu_before": before,
        "gpu_memory_tolerance_mib": tolerance,
    }
    # Reserve the held-out arm before any model work, including interrupted runs.
    manifest_path = output / "run-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    try:
        _gpu_memory(before)
        for case in cases:
            started = time.monotonic()
            runtime = None
            try:
                invocation, segments = _invocation(case, run_plan)
                runtime = requirement_audit_runtime_from_settings(resolved)
                outcome = asyncio.run(_plan(runtime, invocation, timeout))
                if outcome.fallback_used:
                    raise RunnerError("Gemini fallback was used")
                row = _record(
                    case,
                    outcome.ledger,
                    segments,
                    planner.max_atomic_excerpt_units,
                    run_plan.max_planner_attempts,
                )
                row["seconds"] = round(time.monotonic() - started, 3)
            except Exception as error:
                row = {
                    "id": case["id"],
                    "ledger_status": "failed",
                    "issue_codes": [type(error).__name__],
                    "repair_used": False,
                    "max_atomic_excerpt_units": planner.max_atomic_excerpt_units,
                    "requirements": [],
                    "seconds": round(time.monotonic() - started, 3),
                }
                result["cases"].append(row)
                raise
            finally:
                if runtime is not None:
                    runtime.close()
            result["cases"].append(row)
            if row["path_check"] == "unexpected_no_qwen":
                raise RunnerError(f"case {case['id']} completed without a Qwen call")
        manifest["status"] = "passed"
    except Exception as error:
        manifest["status"] = "failed"
        manifest["failure_code"] = type(error).__name__
        raise
    finally:
        manifest["gpu_after"] = _gpu_snapshot(run_plan.gpu_probe_timeout_seconds)
        try:
            manifest["gpu_cleanup"] = _gpu_cleanup(before, manifest["gpu_after"], tolerance)
        except RunnerError as error:
            manifest["gpu_cleanup"] = {"status": "failed", "reason": str(error)}
        if manifest["gpu_cleanup"]["status"] != "passed":
            manifest["status"] = "failed"
        (output / "planner-run-wp13-v1.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        manifest["case_paths"] = {
            path: [row["id"] for row in result["cases"] if row.get("evaluation_path") == path]
            for path in ("qwen_path", "deterministic_path")
        }
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if manifest["status"] != "passed":
        raise RunnerError("GPU memory did not return to baseline within tolerance")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    profile = commands.add_parser("profile")
    profile.add_argument("--base", required=True)
    profile.add_argument("--label", required=True, type=_label)
    profile.add_argument("--seed", required=True, type=int)
    profile.add_argument("--output-root", required=True)
    profile.set_defaults(handler=command_profile)
    run = commands.add_parser("run")
    run.add_argument("--config", required=True)
    run.add_argument("--run-plan", required=True)
    run.add_argument("--label", required=True, type=_label)
    run.add_argument("--output-root", required=True)
    run.add_argument("--confirm-live", action="store_true")
    add_preflight_argument(run)
    run.add_argument("--gpu-memory-tolerance-mib", required=True, type=int)
    run.set_defaults(handler=command_run)
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except RunnerError as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
