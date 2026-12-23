"""R2 WP10 managed llama.cpp VLM requalification (user-run GPU live evidence).

Three subcommands, all project-local and credential-free:

``profile``
    Write an ignored per-run profile ``configs/evaluation/wp10-<label>.local.yaml`` from a
    base managed profile. Only the stage thinking switches and the reasoning-evidence
    directory change; the evidence directory becomes ``<output-root>/<label>/vlm-evidence``
    so every run owns its per-call records.
``stages``
    Run the planner, audit and visual verifier through their production composition seams
    against one managed Qwen server (one heavy model), using a stored durable correction
    request and a stored editor result. Owner IDs carry a per-run token so no two runs
    share one. Requires ``--confirm-live``.
``manifest``
    Bind every evidence file and every per-call VLM record under the output root to the
    exact implementation and profile bytes by SHA-256.

The image, audit and concurrency smokes run through the installed CLI
(``qwen-live-smoke``, ``qwen-audit-smoke``, ``qwen-concurrency-smoke``) with a per-run
profile from ``profile``. Nothing here reads ``.secrets/``, calls a cloud service or edits
the stored inputs. Evidence class: ``gpu_live`` only when actually run on a GPU host.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from image_correction.gpu_preflight import (
    RunBinding,
    add_preflight_argument,
    enforce_preflight,
    runtime_gpu_ids,
)
from image_correction.vlm_runtime import VlmStageRole

ROOT = Path(__file__).resolve().parents[1]
# Artifact-bound: the files whose bytes this evidence certifies. A change to any of
# them makes the evidence stale; re-run it rather than re-binding.
IMPLEMENTATION_SOURCES = (
    "src/image_correction/vlm_runtime.py",
    "src/image_correction/vlm_evidence.py",
    "src/image_correction/qwen_client.py",
    "src/image_correction/vlm_identity.py",
    "src/image_correction/qwen_service.py",
    "src/image_correction/qwen_smoke.py",
    "src/image_correction/config.py",
    "src/image_correction/requirement_runtime.py",
    "src/image_correction/requirement_planner.py",
    "src/image_correction/prompt_segments.py",
    "src/image_correction/requirement_ledger.py",
    "src/image_correction/audit_service.py",
    "src/image_correction/visual_composition.py",
    "src/image_correction/sprint4_evaluation.py",
    "scripts/wp10_vlm_live_requalification.py",
)
MANIFEST_SCHEMA = "r2-wp10-live-evidence-manifest-v2"
MANIFEST_NAME = "evidence-manifest.json"
STAGE_ROLES: tuple[VlmStageRole, ...] = ("planner", "audit", "verification")


class RequalificationError(RuntimeError):
    """A precondition failed; nothing was certified."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _inside_project(value: str | Path, *, under: str) -> Path:
    path = (ROOT / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
    anchor = (ROOT / under).resolve()
    try:
        common = os.path.commonpath([anchor, path])
    except ValueError:
        # Windows raises for paths on different drives; such a path is never inside.
        common = None
    if common != str(anchor) or path == anchor:
        raise RequalificationError(f"{value} must be a path below {under}/")
    return path


def _write_new(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(content)


def _label(value: str) -> str:
    if not value or len(value) > 64 or not all(ch.isalnum() or ch in "-_" for ch in value):
        raise argparse.ArgumentTypeError("label must be 1-64 characters of [A-Za-z0-9_-]")
    return value


def command_profile(args: argparse.Namespace) -> int:
    from image_correction.config import load_profile_yaml, load_runtime_settings

    base_path = _inside_project(args.base, under="configs")
    output_root = _inside_project(args.output_root, under="runs")
    # The strict loader refuses an empty call limit that a safe load would re-dump as null.
    payload = load_profile_yaml(base_path.read_text(encoding="utf-8"))
    vision = payload.get("vision")
    if not isinstance(vision, dict) or vision.get("deployment_mode") != "managed_local":
        raise RequalificationError("the base profile must declare a managed_local vision")
    if args.thinking == "on":
        if args.thinking_budget is None:
            raise RequalificationError("--thinking on requires an explicit --thinking-budget")
        vision["stage_overrides"] = {
            stage: {"thinking": True, "thinking_budget_tokens": args.thinking_budget}
            for stage in STAGE_ROLES
        }
    elif args.thinking_budget is not None:
        raise RequalificationError("--thinking-budget applies only to --thinking on")
    evidence = vision["reasoning_evidence"]
    evidence["persist_reasoning_text"] = bool(args.persist_reasoning_text)
    relative_root = output_root.relative_to(ROOT).as_posix()
    evidence["output_directory"] = f"./{relative_root}/{args.label}/vlm-evidence"
    target = ROOT / "configs" / "evaluation" / f"wp10-{args.label}.local.yaml"
    header = (
        f"# R2 WP10 per-run requalification profile generated from {args.base}.\n"
        "# Ignored local file; tracked profiles keep thinking off (user decision 21).\n"
    )
    body = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
    _write_new(target, (header + body).encode("utf-8"))
    load_runtime_settings(target.relative_to(ROOT).as_posix(), ROOT)
    print(target.relative_to(ROOT).as_posix())
    return 0


class GpuSampler:
    """Poll board memory with bounded ``nvidia-smi`` calls until stopped."""

    def __init__(self, interval_seconds: float) -> None:
        self.samples: list[int] = []
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            used = board_memory_used_mib()
            if used is not None:
                self.samples.append(used)
            self._stop.wait(self._interval)

    def __enter__(self) -> GpuSampler:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=10)


def board_memory_used_mib() -> int | None:
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # decision 756; 0 off Windows
        ).stdout
        return int(output.strip().splitlines()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def _rebind_request_id(value: Any, old: str, new: str) -> Any:
    """Replace ``request_id`` fields equal to ``old`` so a run owns its identifiers."""

    if isinstance(value, dict):
        return {
            key: new if key == "request_id" and item == old else _rebind_request_id(item, old, new)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_rebind_request_id(item, old, new) for item in value]
    return value


def _gate_invocation(
    job_dir: Path, run_token: str, change_kind_ceiling: Any
) -> tuple[Any, str, str]:
    from typing import cast

    from image_correction.audit_service import AuditInvocation
    from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
    from image_correction.correction_gate import CorrectionGateInvocation
    from image_correction.correction_runtime import planning_request
    from image_correction.production_prompt_formats import build_verified_prompt_envelope
    from image_correction.prompts import PromptRole
    from image_correction.qwen_client import LocalImageAttachment
    from image_correction.requirement_planner import PlannerImage, RequirementPlanningInvocation
    from image_correction.vlm_prompts import ImageManifestEntry

    (request_blob,) = job_dir.glob("request-*.blob")
    raw = json.loads(request_blob.read_bytes())
    stored = (
        CorrectionRequestV06.model_validate(raw)
        if raw.get("schema_version") == "0.6"
        else CorrectionRequest.model_validate(raw)
    )
    planned = planning_request(stored)
    if planned.policy.allow_cloud:
        raise RequalificationError("the stored request allows cloud; requalification refuses it")
    stored_request_id = planned.request_id
    run_request_id = f"{stored_request_id}-wp10-{run_token}"
    request = type(planned).model_validate(
        {**planned.model_dump(mode="python"), "request_id": run_request_id}
    )
    evidence = stored.prompt_evidence if isinstance(stored, CorrectionRequestV06) else None
    original = build_verified_prompt_envelope(
        request_id=request.request_id,
        role=PromptRole.ORIGINAL,
        raw_content=request.original_prompt,
        evidence=None if evidence is None else evidence.original,
    )
    (source_path,) = job_dir.glob("source_image-*.blob")
    source = source_path.read_bytes()
    if _sha(source) != request.source_sha256:
        raise RequalificationError("the stored source digest changed")
    planning = RequirementPlanningInvocation(
        request_id=request.request_id,
        allow_cloud=False,
        original_prompt=original,
        enhanced_prompt=None,
        edit_instruction=request.edit_instruction,
        source_image=PlannerImage(
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            media_type=cast(Any, "image/png"),
            width=request.source_size.width,
            height=request.source_size.height,
            data=source,
        ),
    )
    manifest = ImageManifestEntry(
        label="SOURCE",
        image_id=request.source_image_id,
        sha256=request.source_sha256,
        width=request.source_size.width,
        height=request.source_size.height,
    )
    invocation = CorrectionGateInvocation(
        request=request,
        planning=planning,
        audit=AuditInvocation(
            request=request,
            source_image=LocalImageAttachment(manifest, source_path),
            change_kind_ceiling=change_kind_ceiling,
        ),
    )
    return invocation, stored_request_id, run_request_id


def _bound_image_bytes(descriptor: Any, path: Path, label: str) -> bytes:
    """Read one stored image and require the digest and size its descriptor records."""

    if not isinstance(descriptor, dict):
        raise RequalificationError(f"the stored edit request {label} descriptor is invalid")
    data = path.read_bytes()
    if _sha(data) != descriptor.get("sha256") or len(data) != descriptor.get("byte_count"):
        raise RequalificationError(f"the stored {label} image does not match the edit request")
    return data


def _stored_edit_request(verifier_dir: Path) -> Any:
    """Rebuild the stored edit request from JSON plus its hash-bound image files.

    ``edit_request.json`` omits image bytes; ``source.png`` and, for a native-mask
    request, ``mask.png`` supply them after their SHA-256 and byte counts are checked.
    References and a region guide would need their own files, so they are refused.
    Nothing is deserialized as code (WP10 QA P3-1 replaced the earlier pickle).
    """

    from image_correction.editor_contracts import EditRequest

    try:
        raw = json.loads((verifier_dir / "edit_request.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RequalificationError("the stored edit request JSON is unreadable") from error
    if not isinstance(raw, dict) or not isinstance(raw.get("source"), dict):
        raise RequalificationError("the stored edit request JSON is invalid")
    if raw.get("references") or raw.get("region_guide") is not None:
        raise RequalificationError("the stored edit request carries images without stored bytes")
    source = raw["source"]
    source["data"] = _bound_image_bytes(
        source.get("descriptor"), verifier_dir / "source.png", "source"
    )
    native_mask = raw.get("native_mask")
    if native_mask is not None:
        image = native_mask.get("image") if isinstance(native_mask, dict) else None
        if not isinstance(image, dict):
            raise RequalificationError("the stored edit request native mask is invalid")
        image["data"] = _bound_image_bytes(
            image.get("descriptor"), verifier_dir / "mask.png", "native mask"
        )
    return EditRequest.model_validate(raw)


def _verification_inputs(
    authorization_path: Path, verifier_dir: Path, run_token: str, *, registry: Any
) -> tuple[Any, Any, Any, Any, Any, str, str, Any]:
    from image_correction.editor_contracts import EditorResult, EditRequest, ImagePayload
    from image_correction.reviewed_authorizations import ReviewedAuthorizationError
    from image_correction.technical_verifier import TechnicalVerificationReport

    try:
        authorization = registry.resolve_manifest(authorization_path.read_bytes())
    except ReviewedAuthorizationError as error:
        raise RequalificationError(f"stored WP10 authorization refused: {error}") from error
    stored_edit = _stored_edit_request(verifier_dir)
    stored = json.loads((verifier_dir / "pipeline_result.json").read_text(encoding="utf-8"))
    raw = (verifier_dir / "raw.png").read_bytes()
    final = (verifier_dir / "final.png").read_bytes()
    stored_edit_id = stored_edit.request_id
    run_edit_id = f"{stored_edit_id}-wp10-{run_token}"
    edit_request = EditRequest.model_validate(
        _rebind_request_id(stored_edit.model_dump(mode="python"), stored_edit_id, run_edit_id)
    )
    editor = _rebind_request_id(stored["editor_result"], stored_edit_id, run_edit_id)
    editor["candidate"]["data"] = raw
    result = EditorResult.model_validate(editor)
    composite_final = stored["composite"]["final"]
    composite_final["data"] = final
    final_payload = ImagePayload.model_validate(composite_final)
    technical = TechnicalVerificationReport.model_validate(stored["technical_report"])
    if technical.candidate_sha256 != _sha(final):
        raise RequalificationError("the stored technical report does not bind the stored final")
    return (
        authorization.visual_context,
        edit_request,
        result,
        technical,
        final_payload,
        stored_edit_id,
        run_edit_id,
        authorization,
    )


async def _plan_and_audit(runtime: Any, invocation: Any) -> tuple[Any, float]:
    started = time.monotonic()
    outcome = await runtime.coordinator.run(invocation)
    return outcome, time.monotonic() - started


def _call_records(evidence_root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not evidence_root.is_dir():
        return records
    for path in sorted(evidence_root.rglob("*.json")):
        content = path.read_bytes()
        item = json.loads(content)
        text_file = item["reasoning"]["text_file"]
        text_path = path.parent / text_file if text_file else None
        records.append(
            {
                "record_path": path.relative_to(ROOT).as_posix(),
                "record_sha256": _sha(content),
                "reasoning_text_path": None
                if text_path is None
                else text_path.relative_to(ROOT).as_posix(),
                "reasoning_text_sha256": None
                if text_path is None
                else _sha(text_path.read_bytes()),
                "owner_run_id": item["owner_run_id"],
                "stage": item["stage"],
                "stage_role": item["stage_role"],
                "finish_reason": item["finish_reason"],
                "thinking": item["request"]["thinking"],
                "thinking_budget_tokens": item["request"]["thinking_budget_tokens"],
                "content_utf8_bytes": item["content_utf8_bytes"],
                "usage": item["usage"],
                "reasoning": {
                    key: item["reasoning"][key] for key in ("present", "utf8_bytes", "sha256")
                },
            }
        )
    return records


def command_stages(args: argparse.Namespace) -> int:
    if not args.confirm_live:
        raise RequalificationError("stages runs live GPU inference; pass --confirm-live")
    from image_correction.config import load_runtime_settings
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.visual_composition import visual_pipeline_verifier_from_settings
    from image_correction.vlm_arm import vlm_arm_from_settings

    config = _inside_project(args.config, under="configs")
    job_dir = _inside_project(args.job_dir, under="runs")
    authorization_path = _inside_project(args.authorization, under="runs")
    verifier_dir = _inside_project(args.verifier_dir, under="runs")
    output_root = _inside_project(args.output_root, under="runs")
    out = output_root / args.label
    summary_path = out / "summary.json"
    if summary_path.exists():
        raise RequalificationError(f"{summary_path} already exists; use a new label")
    # Step 1 of every GPU run (decision 337(2)): before any model load.
    refused = enforce_preflight(
        ROOT,
        args.preflight_profile,
        RunBinding(
            "wp10_vlm_live_requalification",
            (config.relative_to(ROOT).as_posix(),),
            (out.relative_to(ROOT).as_posix(),),
            groups=("vlm_qwen_gguf",),
            gpu_ids=runtime_gpu_ids(
                ROOT, (config.relative_to(ROOT).as_posix(),), ("vlm_qwen_gguf",)
            ),
        ),
    )
    if refused is not None:
        return refused
    resolved = load_runtime_settings(config.relative_to(ROOT).as_posix(), ROOT)
    vision = resolved.settings.require_vision()
    if vision.deployment_mode != "managed_local":
        raise RequalificationError("stages requires a managed_local vision profile")
    from image_correction.correction_runtime import correction_store_from_runtime
    from image_correction.reviewed_authorizations import (
        ReviewedExecutionRegistry,
        runtime_config_sha256,
    )

    registry = ReviewedExecutionRegistry(
        correction_store_from_runtime(resolved),
        config_sha256=runtime_config_sha256(resolved),
        resolved=resolved,
    )
    evidence_root = resolved.component_paths["vision_reasoning_evidence"]
    run_token = uuid4().hex[:12]
    invocation, stored_request_id, run_request_id = _gate_invocation(
        job_dir, run_token, resolved.settings.policy.change_kind_ceiling
    )
    (
        context,
        edit_request,
        editor_result,
        technical,
        final_payload,
        stored_edit,
        run_edit,
        authorization,
    ) = _verification_inputs(authorization_path, verifier_dir, run_token, registry=registry)
    summary: dict[str, Any] = {
        "schema": "r2-wp10-stage-requalification-v2",
        "evidence_class": "gpu_live (managed llama.cpp; production stage seams)",
        "config": config.relative_to(ROOT).as_posix(),
        "config_sha256": _sha(config.read_bytes()),
        # Decision 412: the VLM arm and role-to-provider table of the profile that ran.
        "vlm_arm": vlm_arm_from_settings(resolved.settings).as_record(),
        "run_token": run_token,
        "owner_ids": {
            "planner_audit": {"stored": stored_request_id, "run": run_request_id},
            "verifier": {"stored": stored_edit, "run": run_edit},
        },
        "runtime": vision.runtime,
        "runtime_release": vision.runtime_release,
        "runtime_revision": vision.runtime_revision,
        "stage_settings": {
            stage: {
                "thinking": vision.request_parameters(stage).thinking,
                "thinking_budget_tokens": vision.request_parameters(stage).thinking_budget_tokens,
                "max_output_tokens": vision.request_parameters(stage).max_output_tokens,
            }
            for stage in STAGE_ROLES
        },
        "evidence_policy": {
            "output_directory": evidence_root.relative_to(ROOT).as_posix(),
            "persist_reasoning_text": vision.reasoning_evidence.persist_reasoning_text,
            "on_write_failure": vision.reasoning_evidence.on_write_failure,
            "retention_seconds": vision.reasoning_evidence.retention_seconds,
            "max_records": vision.reasoning_evidence.max_records,
        },
        "inputs": {
            "job_dir": job_dir.relative_to(ROOT).as_posix(),
            "authorization_sha256": _sha(authorization_path.read_bytes()),
            "verifier_dir": verifier_dir.relative_to(ROOT).as_posix(),
        },
        "gpu_board_used_mib_before": board_memory_used_mib(),
        "cloud_called": False,
        "credential_loaded": False,
    }
    runtime = requirement_audit_runtime_from_settings(resolved)
    # The verifier shares the runtime's managed pool so one server serves every stage.
    visual = visual_pipeline_verifier_from_settings(
        resolved,
        context=context,
        reviewed_plan=authorization.support_request.reviewed_plan,
        authority=registry.resolve_authority(authorization),
        managed_clients=runtime.managed_clients,
    )
    wall = time.monotonic()
    with GpuSampler(args.gpu_sample_seconds) as sampler:
        try:
            outcome, plan_seconds = asyncio.run(_plan_and_audit(runtime, invocation))
            summary["planner_audit"] = {
                "status": outcome.status.value,
                "reason_codes": list(outcome.reason_codes),
                "ledger_sha256": outcome.ledger_sha256,
                "audit_plan_sha256": outcome.audit_plan_sha256,
                "requirement_count": None
                if outcome.ledger is None
                else len(outcome.ledger.requirements),
                "seconds": round(plan_seconds, 2),
            }
            started = time.monotonic()
            try:
                report = visual(
                    edit_request, editor_result, technical, final_candidate=final_payload
                )
                summary["verifier"] = {
                    "status": "completed",
                    "recommendation": report.payload.recommendation,
                    "prompt_revision": report.provenance.prompt_revision,
                    "seconds": round(time.monotonic() - started, 2),
                }
            except Exception as error:
                summary["verifier"] = {
                    "status": "failed",
                    "error": type(error).__name__,
                    "code": getattr(error, "code", None),
                    "seconds": round(time.monotonic() - started, 2),
                }
        finally:
            cleanup_errors = []
            for close in (visual.close, runtime.close):
                try:
                    close()
                except Exception as error:
                    cleanup_errors.append(type(error).__name__)
            summary["cleanup_errors"] = cleanup_errors
    summary["wall_seconds"] = round(time.monotonic() - wall, 2)
    summary["peak_board_gpu_used_mib"] = max(sampler.samples, default=None)
    summary["gpu_samples"] = len(sampler.samples)
    summary["gpu_board_used_mib_after"] = board_memory_used_mib()
    summary["completions"] = [
        record
        for record in _call_records(evidence_root)
        if record["owner_run_id"] in {run_request_id, run_edit}
    ]
    _write_new(summary_path, json.dumps(summary, indent=1).encode("utf-8") + b"\n")
    print(json.dumps(summary, indent=1))
    return 0


def command_manifest(args: argparse.Namespace) -> int:
    output_root = _inside_project(args.output_root, under="runs")
    profiles = [_inside_project(item, under="configs") for item in args.profile]
    excluded = {output_root / name for name in args.exclude}
    evidence: dict[str, str] = {}
    for path in sorted(output_root.rglob("*")):
        if not path.is_file() or path.name == MANIFEST_NAME or path.is_symlink():
            continue
        if any(parent in excluded for parent in path.parents):
            continue
        if "vlm-evidence" in path.relative_to(output_root).parts:
            continue  # Bound below with their parsed identity.
        evidence[path.relative_to(ROOT).as_posix()] = _sha(path.read_bytes())
    calls: list[dict[str, Any]] = []
    for directory in sorted(output_root.glob("*/vlm-evidence")):
        if any(parent in excluded for parent in directory.parents):
            continue
        calls.extend(_call_records(directory))
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "evidence_class": args.evidence_class,
        "python": sys.version.split()[0],
        "implementation_sha256": {
            name: _sha((ROOT / name).read_bytes()) for name in IMPLEMENTATION_SOURCES
        },
        "profile_sha256": {
            path.relative_to(ROOT).as_posix(): _sha(path.read_bytes()) for path in profiles
        },
        "evidence_sha256": evidence,
        "vlm_call_records": calls,
    }
    target = output_root / MANIFEST_NAME
    target.write_bytes(json.dumps(manifest, indent=1, sort_keys=True).encode("utf-8") + b"\n")
    print(target.relative_to(ROOT).as_posix(), len(evidence), "files", len(calls), "calls")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)

    profile = commands.add_parser("profile", help="write an ignored per-run profile")
    profile.add_argument("--base", required=True, help="managed base profile under configs/")
    profile.add_argument("--label", required=True, type=_label)
    profile.add_argument("--output-root", required=True, help="evidence root under runs/")
    profile.add_argument("--thinking", required=True, choices=("off", "on"))
    profile.add_argument("--thinking-budget", type=int, default=None)
    profile.add_argument("--persist-reasoning-text", action="store_true")
    profile.set_defaults(handler=command_profile)

    stages = commands.add_parser("stages", help="run planner, audit and verifier live")
    stages.add_argument("--config", required=True)
    stages.add_argument("--label", required=True, type=_label)
    stages.add_argument("--job-dir", required=True, help="stored durable correction job")
    stages.add_argument("--authorization", required=True, help="stored reviewed authorization")
    stages.add_argument("--verifier-dir", required=True, help="stored editor result directory")
    stages.add_argument("--output-root", required=True)
    stages.add_argument("--gpu-sample-seconds", type=float, required=True)
    stages.add_argument("--confirm-live", action="store_true")
    add_preflight_argument(stages)
    stages.set_defaults(handler=command_stages)

    manifest = commands.add_parser("manifest", help="bind evidence to implementation bytes")
    manifest.add_argument("--output-root", required=True)
    manifest.add_argument("--profile", action="append", default=[])
    manifest.add_argument("--exclude", action="append", default=[])
    manifest.add_argument("--evidence-class", required=True)
    manifest.set_defaults(handler=command_manifest)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except RequalificationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
