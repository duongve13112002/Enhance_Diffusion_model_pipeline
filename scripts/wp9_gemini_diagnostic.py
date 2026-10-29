"""R2 WP9 Gemini diagnostic driver (evaluation only; user-run live evidence).

Two subcommands, both project-local:

``profile``
    Write an ignored per-run profile ``configs/evaluation/wp9-<label>.local.yaml`` from a
    base profile that declares a complete, disabled ``vlm_diagnostic`` block. It enables
    the block for the named stages, sets ``policy.allow_cloud: true`` (the third-party
    data boundary is explicit), removes the correction service and points both evidence
    directories below ``<output-root>/<label>/``. The profile is validated on write.
``run``
    For every case in a case file, run each stage (planner, audit, verification) for three
    arms with identical prompt, images and schema: Qwen thinking off, Qwen thinking on
    (``--qwen-thinking-budget``) and the Gemini diagnostic. ``--dry-run`` prints the plan
    and the paid-call count and touches no network, credential, ledger or GPU. A live run
    needs ``--confirm-live`` and ``--confirm-paid-calls`` equal to the planned count, and
    refuses to start when the plan plus the ledger's recorded calls exceed the cap. The run
    stops at the first systemic Gemini rejection (a 4xx provider failure, a rate limit, a
    credential failure, an exhausted budget or a deterministic local request or transport
    failure), dispatches no later call, records the stop reason and the unspent slots in
    the manifest and exits 3.

Runbook (user decision 42): run a one-call canary first (a local one-case file and
``--gemini-stages planner`` with ``provider_json_schema``; its dry run plans exactly one
Gemini call). A canary manifest carries ``next_step`` and the driver prints it. A model
reply: run the full plan with ``provider_json_schema``. ``http_400`` or another
schema-type 4xx: run the full plan with ``profile --response-format prompt_only``
(1 + 10 = 11 of the 15 slots). A rate limit, ``http_401``/``http_403`` or a credential
failure: stop and report to the user; a different response format cannot help.

Nothing here opens ``.secrets/``; only the project Gemini client loads its credential at
call time. Evidence classes: Gemini ``cloud_live`` and Qwen ``gpu_live``, and only when a
live run actually happened.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import yaml

if TYPE_CHECKING:
    from image_correction.vlm_diagnostic import DiagnosticArm

ROOT = Path(__file__).resolve().parents[1]
# Artifact-bound: the files whose bytes a live run's evidence certifies.
IMPLEMENTATION_SOURCES = (
    "src/image_correction/vlm_diagnostic.py",
    "src/image_correction/config.py",
    "src/image_correction/gemini_call_ledger.py",
    "src/image_correction/sqlite_driver.py",
    "src/image_correction/qwen_client.py",
    "src/image_correction/vlm_runtime.py",
    "src/image_correction/requirement_planner.py",
    "src/image_correction/requirement_ledger.py",
    "src/image_correction/observation_audit.py",
    "src/image_correction/observation_verify.py",
    "src/image_correction/count_claims.py",
    "src/image_correction/count_numerals.py",
    "src/image_correction/language_tables.py",
    "src/image_correction/count_observation.py",
    "src/image_correction/add_counts.py",
    "src/image_correction/production_prompt_formats.py",
    "src/image_correction/vlm_prompts.py",
    "src/image_correction/verification_contracts.py",
    "src/image_correction/audit_plan.py",
    "src/image_correction/gemini_client_pin.py",
    "src/image_correction/gemini_flash_lite_planner.py",
    "src/image_correction/qwen_service.py",
    "scripts/wp9_gemini_diagnostic.py",
)
PLAN_SCHEMA = "r2-wp9-gemini-diagnostic-plan-v1"
MANIFEST_SCHEMA = "r2-wp9-gemini-diagnostic-manifest-v1"
MANIFEST_NAME = "wp9-manifest.json"
EVIDENCE_DIRECTORY_NAME = "diagnostic-evidence"
QWEN_EVIDENCE_DIRECTORY_NAME = "vlm-evidence"
STAGES = ("planner", "audit", "verification")
# Mirrors the ``vlm_diagnostic.response_format_mode`` literal in config.py.
RESPONSE_FORMATS = ("provider_json_schema", "prompt_only")
# Bounded ``nvidia-smi`` probe for environment metadata only (seconds).
_GPU_PROBE_TIMEOUT_SECONDS = 5


class DiagnosticDriverError(RuntimeError):
    """A precondition failed; no paid call was made by this step."""


class SystemicRejectionStopError(RuntimeError):
    """A Gemini result shows every later call would fail the same way.

    The run stops at once so no further paid call is dispatched. The partial results
    are already in the caller's result list, which the manifest records.
    """

    def __init__(self, reason: dict[str, Any]) -> None:
        super().__init__(reason["outcome"])
        self.reason = reason


# Deterministic local defects: the same request or client construction fails again.
_LOCAL_SYSTEMIC_CODES = frozenset({"local_request_error", "local_transport_error"})
# Access or quota failures that a different response format cannot fix (user decision 42).
_ACCESS_FAILURE_CODES = frozenset({"http_401", "http_403"})


def systemic_rejection(result: Any) -> bool:
    """Return whether a Gemini result must stop the run before any later paid call.

    Stops on a 4xx provider failure, a rate limit, a credential failure, an exhausted
    budget and a deterministic local request or transport defect. A 5xx, network
    failure, timeout, refusal or schema failure is recorded and the run continues.
    """

    outcome = result.outcome.value
    if outcome in {"rate_limited", "credential_failure", "budget_exhausted"}:
        return True
    code = result.failure_code or ""
    return outcome == "provider_failure" and (
        code.startswith("http_4") or code in _LOCAL_SYSTEMIC_CODES
    )


def canary_next_step(manifest: Mapping[str, Any]) -> dict[str, str]:
    """Derive the runbook's next step from a one-call canary manifest (user decision 42).

    A model reply keeps the canary's response format. A schema-type 4xx with the
    provider schema switches the full plan to ``prompt_only``. A 401/403, a rate
    limit, a credential failure or anything else stops for the user, because a
    different response format cannot fix it.
    """

    response_format = manifest["gemini"]["response_format_mode"]
    if manifest.get("gemini_model_replies", 0) >= 1:
        return {
            "action": "run_full_plan",
            "response_format": response_format,
            "reason": "the canary returned a model reply",
        }
    stop = manifest.get("stop_reason") or {}
    code = stop.get("failure_code") or ""
    outcome = stop.get("outcome")
    if (
        outcome == "provider_failure"
        and code.startswith("http_4")
        and code not in _ACCESS_FAILURE_CODES
        and response_format == "provider_json_schema"
    ):
        return {
            "action": "run_full_plan",
            "response_format": "prompt_only",
            "reason": f"the provider schema was rejected ({code})",
        }
    detail = f"{outcome}:{code}" if outcome else manifest.get("status", "unknown")
    return {
        "action": "stop_and_report_to_user",
        "response_format": response_format,
        "reason": f"no model reply ({detail}); a different response format cannot help",
    }


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _inside(root: Path, value: str | Path, *, under: str) -> Path:
    path = (root / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
    anchor = (root / under).resolve()
    try:
        common = os.path.commonpath([anchor, path])
    except ValueError:
        # Windows raises for paths on different drives; such a path is never inside.
        common = None
    if common != str(anchor) or path == anchor:
        raise DiagnosticDriverError(f"{value} must be a path below {under}/")
    return path


def _write_new(path: Path, content: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(content)
    except FileExistsError as error:
        raise DiagnosticDriverError(f"{path.name} already exists; use a new label") from error


def _label(value: str) -> str:
    if not value or len(value) > 48 or not all(ch.isalnum() or ch in "-_" for ch in value):
        raise argparse.ArgumentTypeError("label must be 1-48 characters of [A-Za-z0-9_-]")
    return value


def _stages(value: str) -> tuple[str, ...]:
    chosen = tuple(dict.fromkeys(item.strip() for item in value.split(",") if item.strip()))
    if not chosen or any(item not in STAGES for item in chosen):
        raise argparse.ArgumentTypeError(f"stages must be a comma list of {', '.join(STAGES)}")
    return chosen


def build_profile_payload(
    base: Mapping[str, Any],
    *,
    label: str,
    output_root: str,
    gemini_stages: Sequence[str],
    response_format: str | None = None,
) -> dict[str, Any]:
    """Return the per-run evaluation profile derived from a base profile.

    ``response_format`` overrides ``vlm_diagnostic.response_format_mode`` when given;
    ``None`` keeps the base profile's value.
    """

    payload = copy.deepcopy(dict(base))
    diagnostic = payload.get("vlm_diagnostic")
    if not isinstance(diagnostic, dict):
        raise DiagnosticDriverError("the base profile must declare a vlm_diagnostic block")
    vision = payload.get("vision")
    if not isinstance(vision, dict) or vision.get("deployment_mode") != "managed_local":
        raise DiagnosticDriverError("the base profile must declare a managed_local vision")
    planner = payload.get("requirement_planner")
    if not isinstance(planner, dict) or not isinstance(planner.get("gemini_fallback"), dict):
        raise DiagnosticDriverError("the base profile must declare requirement_planner settings")
    # The planner's own Gemini fallback never runs next to the diagnostic arm.
    planner["gemini_fallback"]["enabled"] = False
    diagnostic["enabled"] = True
    if response_format is not None:
        if response_format not in RESPONSE_FORMATS:
            raise DiagnosticDriverError(f"response format must be one of {RESPONSE_FORMATS}")
        diagnostic["response_format_mode"] = response_format
    diagnostic["stage_routes"] = {
        stage: "gemini_diagnostic" if stage in gemini_stages else "configured_vision"
        for stage in STAGES
    }
    diagnostic["evidence_directory"] = f"./{output_root}/{label}/{EVIDENCE_DIRECTORY_NAME}"
    vision["reasoning_evidence"]["output_directory"] = (
        f"./{output_root}/{label}/{QWEN_EVIDENCE_DIRECTORY_NAME}"
    )
    policy = payload.setdefault("policy", {})
    if not isinstance(policy, dict):
        raise DiagnosticDriverError("the base profile policy must be a mapping")
    # The Gemini arm sends case images to a third party; that boundary is explicit here.
    policy["allow_cloud"] = True
    # No correction service may run next to the paid diagnostic arm.
    payload["correction"] = None
    # A partial result is labelled by the correction service's automatic disposition record
    # (decision 321(3)); the base profile's value (decision 499) is meaningless without that
    # service, and the loader refuses it, so this evaluation-only profile closes it.
    policy["allow_partial_result"] = False
    pipeline = payload.get("generation_pipeline")
    handoff = pipeline.get("correction") if isinstance(pipeline, dict) else None
    permissions = handoff.get("permissions") if isinstance(handoff, dict) else None
    if isinstance(permissions, dict) and "partial_result" in permissions:
        # The generation handoff may not ask for more than the policy allows.
        permissions["partial_result"] = False
    payload["profile"] = f"wp9-gemini-diagnostic-{label}"
    return payload


def command_profile(args: argparse.Namespace, root: Path) -> int:
    from image_correction.config import load_profile_yaml, load_runtime_settings

    base_path = _inside(root, args.base, under="configs")
    output_root = _inside(root, args.output_root, under="runs")
    # The strict loader refuses an empty call limit that a safe load would re-dump as null.
    base = load_profile_yaml(base_path.read_text(encoding="utf-8"))
    if not isinstance(base, dict):
        raise DiagnosticDriverError("the base profile must be a mapping")
    payload = build_profile_payload(
        base,
        label=args.label,
        output_root=output_root.relative_to(root).as_posix(),
        gemini_stages=args.gemini_stages,
        response_format=args.response_format,
    )
    target = root / "configs" / "evaluation" / f"wp9-{args.label}.local.yaml"
    header = (
        f"# R2 WP9 Gemini diagnostic profile generated from {args.base}.\n"
        "# Ignored local file: evaluation only, third-party data boundary, never production.\n"
    )
    body = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
    _write_new(target, (header + body).encode("utf-8"))

    try:
        load_runtime_settings(target.relative_to(root).as_posix(), root)
    except Exception:
        target.unlink()
        raise
    print(target.relative_to(root).as_posix())
    return 0


@dataclass(frozen=True)
class _CaseInputs:
    case: Any
    source: Any
    candidate: Any | None
    invocation: Any
    structured: Any


@dataclass(frozen=True)
class _RunContext:
    config: Path
    resolved: Any
    diagnostic: Any
    planner: Any
    cases_path: Path
    cases: tuple[_CaseInputs, ...]
    plan: Any


def _load_context(args: argparse.Namespace, root: Path) -> _RunContext:
    from image_correction.config import load_runtime_settings
    from image_correction.requirement_ledger import LedgerStatus
    from image_correction.vlm_diagnostic import (
        case_planning_invocation,
        load_case_image,
        load_diagnostic_cases,
        plan_diagnostic,
        structured_case_ledger,
    )

    config = _inside(root, args.config, under="configs/evaluation")
    resolved = load_runtime_settings(config.relative_to(root).as_posix(), root)
    settings = resolved.settings
    diagnostic = settings.vlm_diagnostic
    if diagnostic is None or not diagnostic.enabled:
        raise DiagnosticDriverError("the profile does not enable vlm_diagnostic")
    planner = settings.requirement_planner
    if planner is None:
        raise DiagnosticDriverError("the profile must declare requirement_planner settings")
    cases_path = _inside(root, args.cases, under="configs")
    cases = load_diagnostic_cases(root, cases_path.relative_to(root).as_posix())
    inputs: list[_CaseInputs] = []
    for case in cases:
        source = load_case_image(
            root, case.source, label="SOURCE", image_id=f"{case.case_id}-source"
        )
        candidate = (
            None
            if case.verification is None
            else load_case_image(
                root,
                case.verification.candidate,
                label="CANDIDATE",
                image_id=f"{case.case_id}-candidate",
            )
        )
        invocation = case_planning_invocation(case, source)
        structured = structured_case_ledger(
            invocation, max_atomic_excerpt_units=planner.max_atomic_excerpt_units
        )
        inputs.append(_CaseInputs(case, source, candidate, invocation, structured))
    plan = plan_diagnostic(
        cases,
        settings=diagnostic,
        structured_complete={
            item.case.case_id: item.structured.status is LedgerStatus.COMPLETE for item in inputs
        },
    )
    return _RunContext(config, resolved, diagnostic, planner, cases_path, tuple(inputs), plan)


def _qwen_arm_settings(context: _RunContext, thinking_budget: int) -> dict[str, dict[str, Any]]:
    """Validate both Qwen arms before any work; the off arm keeps the tracked settings."""

    from image_correction.vlm_runtime import runtime_adapter

    vision = context.resolved.settings.require_vision()
    arms: dict[str, dict[str, Any]] = {"qwen_thinking_off": {}, "qwen_thinking_on": {}}
    for stage in STAGES:
        off = vision.request_parameters(stage)
        if off.thinking:
            raise DiagnosticDriverError(
                f"the thinking-off arm needs thinking disabled for {stage} (decision 21)"
            )
        try:
            on = replace(off, thinking=True, thinking_budget_tokens=thinking_budget)
            runtime_adapter(vision.runtime).validate(on)
        except ValueError as error:
            raise DiagnosticDriverError(f"the thinking-on arm is invalid for {stage}") from error
        for arm, parameters in (("qwen_thinking_off", off), ("qwen_thinking_on", on)):
            arms[arm][stage] = {**asdict(parameters), "stop": list(parameters.stop)}
    return arms


def _plan_document(
    context: _RunContext, root: Path, qwen_arms: Mapping[str, Any]
) -> dict[str, Any]:
    from image_correction.vlm_diagnostic import planner_stage

    diagnostic = context.diagnostic
    prompts: dict[str, Any] = {}
    for item in context.cases:
        entry: dict[str, Any] = {
            "role": item.case.role,
            "source_sha256": item.source.sha256,
            "candidate_sha256": None if item.candidate is None else item.candidate.sha256,
            "structured_ledger": item.structured.status.value,
        }
        if item.structured.status.value != "complete":
            request, _ = planner_stage(
                item.invocation,
                include_source_image=context.planner.include_source_image,
                max_atomic_excerpt_units=context.planner.max_atomic_excerpt_units,
                min_blocking_uncovered_run_units=context.planner.min_blocking_uncovered_run_units,
                max_uncovered_unit_fraction=context.planner.max_uncovered_unit_fraction,
            )
            entry["planner"] = {
                "prompt_revision": request.prompt_revision,
                "prompt_sha256": request.prompt_sha256,
                "response_schema_sha256": request.response_schema_sha256,
                "image_count": len(request.images),
            }
        prompts[item.case.case_id] = entry
    return {
        "schema": PLAN_SCHEMA,
        "config": context.config.relative_to(root).as_posix(),
        "config_sha256": _sha(context.config.read_bytes()),
        "cases_file": context.cases_path.relative_to(root).as_posix(),
        "cases_sha256": _sha(context.cases_path.read_bytes()),
        "purpose": diagnostic.purpose,
        "data_boundary": diagnostic.data_boundary,
        "gemini": {
            "provider": diagnostic.provider,
            "model": diagnostic.model,
            "thinking_level": diagnostic.thinking_level,
            "response_format_mode": diagnostic.response_format_mode,
            "max_paid_calls": _record_cap(diagnostic.max_paid_calls),
            "transport_retries": diagnostic.transport_retries,
            "max_attempts_per_call": diagnostic.max_attempts_per_call,
            "stage_routes": diagnostic.stage_routes.model_dump(mode="json"),
        },
        "qwen_arms": dict(qwen_arms),
        "parity_caveats": _parity_caveats(context, qwen_arms),
        "planned_gemini_calls": context.plan.gemini_calls,
        "planned_qwen_calls": context.plan.qwen_calls,
        "within_cap": context.plan.gemini_calls <= _cap(diagnostic.max_paid_calls),
        "stages": [stage.as_json() for stage in context.plan.stages],
        "cases": prompts,
    }


def _parity_caveats(context: _RunContext, qwen_arms: Mapping[str, Any]) -> dict[str, Any]:
    """State where the arms are not bound identically, so a reader does not misread it."""

    diagnostic = context.diagnostic
    vision = context.resolved.settings.require_vision()
    return {
        "max_output_tokens": {
            "gemini": diagnostic.max_output_tokens,
            "qwen": {
                arm: {stage: qwen_arms[arm][stage]["max_output_tokens"] for stage in STAGES}
                for arm in ("qwen_thinking_off", "qwen_thinking_on")
            },
        },
        "max_response_bytes": {
            "gemini": diagnostic.max_response_bytes,
            "qwen": vision.max_response_bytes,
        },
        "notes": [
            "The arms use their own output-token caps; a truncation in one arm only can be "
            "a cap difference, not a model difference.",
            "The Qwen thinking-on budget is spent inside the Qwen output cap.",
            "Whether Gemini counts thinking tokens against max_output_tokens was not "
            "verified by this driver.",
            "Each arm's reply is bounded by its own max_response_bytes before parsing.",
        ],
    }


def board_memory_used_mib() -> int | None:
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=_GPU_PROBE_TIMEOUT_SECONDS,
            check=True,
        ).stdout
        return int(output.strip().splitlines()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def _language_data_bindings(root: Path) -> dict[str, str]:
    """Content digests of the language data files the hashed readers load (R-255).

    Like a missing implementation source, a root without the data files records no binding.
    """

    from image_correction.language_tables import (
        configure_language_data_root_if_present,
        language_data_bindings,
    )

    if not configure_language_data_root_if_present(root):
        return {}
    return language_data_bindings(IMPLEMENTATION_SOURCES)


def command_run(args: argparse.Namespace, root: Path) -> int:
    if args.dry_run == args.confirm_live:
        raise DiagnosticDriverError("choose exactly one of --dry-run and --confirm-live")
    if args.qwen_thinking_budget < 1:
        raise DiagnosticDriverError("--qwen-thinking-budget must be positive")
    context = _load_context(args, root)
    omissions = args.provider_schema_omit
    if omissions and context.diagnostic.response_format_mode != "provider_json_schema":
        raise DiagnosticDriverError("--provider-schema-omit needs the provider_json_schema format")
    qwen_arms = _qwen_arm_settings(context, args.qwen_thinking_budget)
    plan = _plan_document(context, root, qwen_arms)
    plan["gemini"]["provider_schema_omissions"] = sorted(omissions)
    if args.dry_run:
        plan.update(
            mode="dry_run",
            network_called=False,
            credential_loaded=False,
            ledger_opened=False,
            gpu_used=False,
        )
        print(json.dumps(plan, indent=1, ensure_ascii=False))
        if not plan["within_cap"]:
            raise DiagnosticDriverError(
                f"planned {plan['planned_gemini_calls']} Gemini calls exceed the cap of "
                f"{_record_cap(context.diagnostic.max_paid_calls)}"
            )
        return 0
    return _run_live(args, root, context, plan)


def _run_live(
    args: argparse.Namespace,
    root: Path,
    context: _RunContext,
    plan: dict[str, Any],
) -> int:
    from image_correction.gemini_call_ledger import (
        GeminiCallLedger,
        GeminiCallLedgerError,
        GeminiCallRole,
    )

    diagnostic = context.diagnostic
    planned = context.plan.gemini_calls
    if planned > _cap(diagnostic.max_paid_calls):
        raise DiagnosticDriverError(
            f"planned {planned} Gemini calls exceed the cap of "
            f"{_record_cap(diagnostic.max_paid_calls)}"
        )
    if args.confirm_paid_calls != planned:
        raise DiagnosticDriverError(
            f"--confirm-paid-calls must equal the planned Gemini call count ({planned})"
        )
    output_root = _inside(root, args.output_root, under="runs")
    out = output_root / args.label
    components = context.resolved.component_paths
    if components["vlm_diagnostic_evidence"] != out / EVIDENCE_DIRECTORY_NAME:
        raise DiagnosticDriverError("the profile evidence directory does not match the label")
    manifest_path = out / MANIFEST_NAME
    if manifest_path.exists():
        raise DiagnosticDriverError(f"{manifest_path} already exists; use a new label")
    try:
        ledger = GeminiCallLedger(
            root,
            components["vlm_diagnostic_call_ledger"],
            sqlite_policy=diagnostic.sqlite_policy,
            image_edit_limit=None,
            planner_limit=None,
            diagnostic_limit=_cap(diagnostic.max_paid_calls),
            busy_timeout_ms=diagnostic.ledger_busy_timeout_ms,
        )
        used_before = asyncio.run(ledger.used(GeminiCallRole.DIAGNOSTIC))
    except GeminiCallLedgerError as error:
        # Preflight: nothing was dispatched, so no manifest is written for this refusal.
        raise DiagnosticDriverError("the diagnostic call ledger could not be read") from error
    if used_before + planned > _cap(diagnostic.max_paid_calls):
        raise DiagnosticDriverError(
            f"the ledger already records {used_before} diagnostic calls; {planned} more "
            f"would exceed the cap of {_record_cap(diagnostic.max_paid_calls)}"
        )
    run_token = uuid4().hex[:12]
    manifest: dict[str, Any] = {
        **plan,
        "schema": MANIFEST_SCHEMA,
        "mode": "live",
        "run_token": run_token,
        "evidence_class": {"gemini_diagnostic": "cloud_live", "qwen": "gpu_live"},
        "ledger": {
            "path": components["vlm_diagnostic_call_ledger"].relative_to(root).as_posix(),
            "sqlite_identity": ledger.sqlite_identity.as_dict(),
            "used_before": used_before,
        },
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "gpu_board_used_mib_before": board_memory_used_mib(),
        },
        "implementation": {
            **{
                path: _sha((root / path).read_bytes())
                for path in IMPLEMENTATION_SOURCES
                if (root / path).is_file()
            },
            **_language_data_bindings(root),
        },
    }
    started = time.monotonic()
    exit_code = 0
    # Filled in place stage by stage, so every exit path records the partial results.
    results: list[dict[str, Any]] = []
    manifest["results"] = results
    try:
        _execute(args, root, context, ledger, run_token, plan["qwen_arms"], results)
        manifest["status"] = "completed"
    except SystemicRejectionStopError as stop:
        # Recorded, not raised: the stop is the designed outcome of a systemic rejection.
        manifest["status"] = "stopped_systemic_rejection"
        manifest["stop_reason"] = stop.reason
        exit_code = 3
    except BaseException as error:
        # Interrupts are recorded too, so a partial paid run always leaves its manifest.
        manifest["status"] = "aborted"
        manifest["abort_reason"] = type(error).__name__
        raise
    finally:
        manifest["wall_seconds"] = round(time.monotonic() - started, 2)
        _finish_manifest(manifest, ledger, planned, _cap(diagnostic.max_paid_calls))
        if planned == 1:
            # A one-call run is the canary; state the runbook's next step.
            manifest["next_step"] = canary_next_step(manifest)
        manifest["environment"]["gpu_board_used_mib_after"] = board_memory_used_mib()
        _write_new(
            manifest_path,
            json.dumps(manifest, indent=1, ensure_ascii=False).encode("utf-8") + b"\n",
        )
        print(manifest_path.relative_to(root).as_posix())
        if "next_step" in manifest:
            step = manifest["next_step"]
            print(
                f"canary next step: {step['action']} "
                f"(response format {step['response_format']}): {step['reason']}"
            )
    return exit_code


def _cap(limit: int | None) -> int:
    """The ledger ceiling of the profile's ``max_paid_calls`` (``null`` is the storage bound)."""

    from image_correction.call_limits import ledger_ceiling

    return ledger_ceiling(limit)


def _record_cap(limit: int | None) -> int | str:
    """The manifest value of ``max_paid_calls``: the integer, or ``unlimited``."""

    from image_correction.call_limits import record_limit

    return record_limit(limit)


def _finish_manifest(manifest: dict[str, Any], ledger: Any, planned: int, cap: int) -> None:
    """Record ledger totals and the Gemini reply count; a ledger error is recorded, not raised."""

    from image_correction.gemini_call_ledger import GeminiCallRole

    gemini = [
        stage["gemini_diagnostic"]
        for case in manifest.get("results", [])
        for stage in case.get("stages", {}).values()
        if "gemini_diagnostic" in stage
    ]
    manifest["gemini_results_recorded"] = len(gemini)
    manifest["gemini_calls_dispatched"] = sum(item["paid_call_dispatched"] for item in gemini)
    # The canary gate: a model reply (any text) arrived, whatever its validity.
    manifest["gemini_model_replies"] = sum(item["reply_received"] for item in gemini)
    ledger_record = manifest["ledger"]
    try:
        used_after = asyncio.run(ledger.used(GeminiCallRole.DIAGNOSTIC))
    except Exception as error:
        ledger_record.update(used_after=None, error=type(error).__name__)
        manifest["unspent_planned_calls"] = None
        manifest["remaining_ledger_slots"] = None
        return
    ledger_record["used_after"] = used_after
    manifest["unspent_planned_calls"] = planned - (used_after - ledger_record["used_before"])
    manifest["remaining_ledger_slots"] = cap - used_after


def _execute(
    args: argparse.Namespace,
    root: Path,
    context: _RunContext,
    ledger: Any,
    run_token: str,
    qwen_arms: Mapping[str, Mapping[str, Any]],
    results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Run every planned stage for the three arms; the Qwen pool is always stopped.

    Each case record is appended to ``results`` before its first stage and updated
    after every arm, so a stop or an abort leaves the finished work in place.
    """

    from image_correction.qwen_client import (
        ManagedQwenClientPool,
        QwenClient,
        vlm_evidence_sink_from_settings,
    )
    from image_correction.secrets import SecretLoader
    from image_correction.vlm_diagnostic import (
        DiagnosticEvidenceWriter,
        GeminiDiagnosticStageClient,
    )

    resolved = context.resolved
    diagnostic = context.diagnostic
    components = resolved.component_paths
    writer = DiagnosticEvidenceWriter(root, components["vlm_diagnostic_evidence"], run_id=run_token)
    gemini = GeminiDiagnosticStageClient(
        diagnostic,
        ledger=ledger,
        secret_loader=SecretLoader(resolved.project_paths),
        evidence=writer,
        provider_schema_omissions=args.provider_schema_omit,
    )
    evidence_sink = vlm_evidence_sink_from_settings(resolved)
    budget = args.qwen_thinking_budget

    def thinking_on_client(config: Any) -> QwenClient:
        request = replace(config.request, thinking=True, thinking_budget_tokens=budget)
        return QwenClient(
            project_root=resolved.project_paths.root,
            config=replace(config, request=request),
            evidence_sink=evidence_sink,
        )

    off_pool = ManagedQwenClientPool(resolved)
    on_pool = ManagedQwenClientPool(
        resolved, pool=off_pool.pool, client_context_builder=thinking_on_client
    )
    pools: dict[DiagnosticArm, Any] = {"qwen_thinking_off": off_pool, "qwen_thinking_on": on_pool}
    try:
        for item in context.cases:
            record: dict[str, Any] = {
                "case_id": item.case.case_id,
                "role": item.case.role,
                "stages": {},
            }
            results.append(record)
            _run_case(root, item, context, gemini, writer, pools, run_token, qwen_arms, record)
        return results
    finally:
        off_pool.stop()


def _run_case(
    root: Path,
    item: _CaseInputs,
    context: _RunContext,
    gemini: Any,
    writer: Any,
    pools: Mapping[DiagnosticArm, Any],
    run_token: str,
    qwen_arms: Mapping[str, Mapping[str, Any]],
    record: dict[str, Any],
) -> dict[str, Any]:
    from image_correction.requirement_ledger import LedgerStatus
    from image_correction.vlm_diagnostic import (
        audit_stage,
        planner_stage,
        run_qwen_stage,
        verification_stage,
    )

    case_id = item.case.case_id
    vision = context.resolved.settings.require_vision()
    diagnostic = context.diagnostic

    def run_arms(
        stage: str, request: Any, validator_for: Callable[[DiagnosticArm], Any]
    ) -> dict[str, Any]:
        results: dict[str, Any] = {}
        for arm, pool in pools.items():
            with pool.lease(stage=stage) as client:
                results[arm] = run_qwen_stage(
                    client,
                    request,
                    case_id=case_id,
                    arm=arm,
                    owner_run_id=f"wp9-{run_token}-{case_id}-{arm}",
                    validator=validator_for(arm),
                    max_response_bytes=vision.max_response_bytes,
                    request_settings={"runtime": vision.runtime, **qwen_arms[arm][stage]},
                    evidence=writer,
                )
            record["stages"][stage] = _summaries(root, results)
        if diagnostic.stage_routes.provider_for(stage) == "gemini_diagnostic":
            outcome = asyncio.run(
                gemini.complete(
                    request, case_id=case_id, validator=validator_for("gemini_diagnostic")
                )
            )
            results["gemini_diagnostic"] = outcome
            record["stages"][stage] = _summaries(root, results)
            if systemic_rejection(outcome):
                raise SystemicRejectionStopError(
                    {
                        "case_id": case_id,
                        "stage": stage,
                        "outcome": outcome.outcome.value,
                        "failure_code": outcome.failure_code,
                    }
                )
        return results

    ledger = item.structured if item.structured.status is LedgerStatus.COMPLETE else None
    ledger_source = "structured" if ledger is not None else None
    if ledger is None:
        request, validator_for = planner_stage(
            item.invocation,
            include_source_image=context.planner.include_source_image,
            max_atomic_excerpt_units=context.planner.max_atomic_excerpt_units,
            min_blocking_uncovered_run_units=context.planner.min_blocking_uncovered_run_units,
            max_uncovered_unit_fraction=context.planner.max_uncovered_unit_fraction,
        )
        planner_results = run_arms("planner", request, validator_for)
        record["stages"]["planner"] = _summaries(root, planner_results)
        # Fixed precedence: the audit input never depends on which arm looks best.
        for arm in ("qwen_thinking_off", "qwen_thinking_on", "gemini_diagnostic"):
            result = planner_results.get(arm)
            if result is not None and result.valid and result.value.complete:
                ledger, ledger_source = result.value.ledger, arm
                break
    else:
        record["stages"]["planner"] = {"status": "not_applicable"}
    record["audit_ledger_source"] = ledger_source
    if ledger is None:
        record["stages"]["audit"] = {"status": "not_run", "reason": "no_complete_ledger"}
        record["stages"]["verification"] = {"status": "not_run", "reason": "no_complete_ledger"}
        return record
    request, validator = audit_stage(ledger, original_prompt=item.case.prompt, source=item.source)
    record["stages"]["audit"] = _summaries(root, run_arms("audit", request, lambda _arm: validator))
    if item.candidate is None or item.case.verification is None:
        record["stages"]["verification"] = {"status": "not_run", "reason": "no_candidate"}
        return record
    request, validator = verification_stage(
        ledger,
        original_prompt=item.case.prompt,
        source=item.source,
        candidate=item.candidate,
        preservation_goals=item.case.verification.preservation_goals,
        change_scope=item.case.verification.change_scope,
    )
    record["stages"]["verification"] = _summaries(
        root, run_arms("verification", request, lambda _arm: validator)
    )
    return record


def _summaries(root: Path, results: Mapping[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for arm, result in results.items():
        path = result.evidence_path
        summary[arm] = {
            "provider": result.provider,
            "model": result.model,
            "outcome": result.outcome.value,
            "valid": result.valid,
            "failure_code": result.failure_code,
            "finish_reason": result.finish_reason,
            "paid_call_dispatched": result.paid_call_dispatched,
            "reply_received": result.raw_text is not None,
            "latency_seconds": None
            if result.latency_seconds is None
            else round(result.latency_seconds, 3),
            "usage": result.usage.as_json(),
            "evidence_record": None if path is None else path.relative_to(root).as_posix(),
            "evidence_sha256": None if path is None else _sha(path.read_bytes()),
        }
        value = result.value
        if value is not None and hasattr(value, "complete"):
            summary[arm]["ledger_complete"] = value.complete
            summary[arm]["blocking_issue_codes"] = list(value.blocking_issue_codes)
    return summary


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    commands = parser.add_subparsers(dest="command", required=True)
    profile = commands.add_parser("profile", help="write an ignored per-run diagnostic profile")
    profile.add_argument("--base", required=True, help="base profile under configs/")
    profile.add_argument("--label", required=True, type=_label)
    profile.add_argument("--output-root", required=True, help="evidence root under runs/")
    profile.add_argument(
        "--gemini-stages", required=True, type=_stages, help="comma list of stages for Gemini"
    )
    profile.add_argument(
        "--response-format",
        choices=RESPONSE_FORMATS,
        default=None,
        help="override vlm_diagnostic.response_format_mode (default: keep the base value)",
    )
    run = commands.add_parser("run", help="plan (--dry-run) or run the diagnostic live")
    run.add_argument("--config", required=True, help="wp9 profile under configs/evaluation/")
    run.add_argument("--cases", required=True, help="case file under configs/")
    run.add_argument("--label", required=True, type=_label)
    run.add_argument("--output-root", required=True, help="evidence root under runs/")
    run.add_argument("--qwen-thinking-budget", required=True, type=int)
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--confirm-live", action="store_true")
    run.add_argument("--confirm-paid-calls", type=int, default=None)
    run.add_argument(
        "--provider-schema-omit",
        type=_omissions,
        default=frozenset(),
        help="comma list of schema keyword groups left out of the Gemini schema to locate a "
        "provider rejection (integer_enum, array_bounds, additional_properties); every arm "
        "is still checked against the full schema",
    )
    return parser


def _omissions(value: str) -> frozenset[str]:
    from image_correction.vlm_diagnostic import PROVIDER_SCHEMA_OMISSIONS

    names = frozenset(item.strip() for item in value.split(",") if item.strip())
    unknown = names - PROVIDER_SCHEMA_OMISSIONS
    if not names or unknown:
        raise argparse.ArgumentTypeError(
            f"choose from {', '.join(sorted(PROVIDER_SCHEMA_OMISSIONS))}"
        )
    return names


def main(argv: list[str] | None = None, *, root: Path = ROOT) -> int:
    from image_correction.config import ConfigurationError
    from image_correction.vlm_diagnostic import VlmDiagnosticError

    args = _parser().parse_args(argv)
    commands: dict[str, Callable[[argparse.Namespace, Path], int]] = {
        "profile": command_profile,
        "run": command_run,
    }
    try:
        return commands[args.command](args, root)
    except (DiagnosticDriverError, ConfigurationError, VlmDiagnosticError) as error:
        print(f"wp9_gemini_diagnostic: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
