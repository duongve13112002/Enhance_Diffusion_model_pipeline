"""R3-PHASE-A0 item c: planner-only run of the user's prompt set (trusted-ledger rate).

Production planner path only (``requirement_audit_runtime_from_settings`` -> ``runtime.planner``):
generation prompts through ``plan_generation_prompt``; edit prompts through the same
``RequirementPlanningInvocation`` the correction flow builds (SOURCE attached, shown only
when the profile sets ``include_source_image``). No editor, retrieval or enhancement runs.

Routes:
- ``local``: every case with ``allow_cloud=False`` (no cloud call possible); the managed
  local VLM is started on demand by the runtime and stopped by ``aclose``.
- ``claude``: the cases named by ``--cases`` with a Claude primary planner profile and
  ``allow_cloud=True``; the call ledger is read before every case and the run stops before
  a case that could exceed ``--max-calls``.

Edit cases without a source image (V.d) are recorded ``not_run``. Output: ``results.json``.

Output content (PM ruling, T-PLANNER-OBS fix 1): ``results.json`` is a local diagnostic file of
our own pre-registered prompts. ``describe`` writes the ledger excerpts there, and ``detail_view``
adds the prompt spans that each issue, item and uncovered run of an attempt's detail locates, so a
failed attempt shows which words it named. An unlocated item (the reply excerpt was not in the
prompt) shows ``text: None``: reply text that is not prompt text never reaches the file. The job
record itself stays payload-free; only this script reads spans back against the prompt.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
    GpuSampler,
    PromptCase,
    load_prompt_set,
    require_inside,
    sha256_bytes,
)

if TYPE_CHECKING:
    from image_correction.claude_settings import ClaudeLedgerSettings

# Haiku call cap of this task (brief: at most 15 paid calls); a hard ceiling of the script.
TASK_CLAUDE_CALL_CEILING = 15
_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def ledger_counts(ledger: Path, settings: ClaudeLedgerSettings | None) -> dict[str, int]:
    """Read-only ``role/state -> count`` of the Claude call ledger (empty if absent).

    A profile without a ``claude`` block has no ledger settings and so no cloud calls.
    """

    from image_correction.claude_call_ledger import read_ledger_state_counts

    if settings is None:
        return {}
    counts = read_ledger_state_counts(ledger, settings)
    return {f"{role}/{state}": total for (role, state), total in counts.items()}


def calls_between(before: dict[str, int], after: dict[str, int]) -> int:
    return sum(after.values()) - sum(before.values())


def select_cases(cases: list[PromptCase], wanted: list[str] | None) -> list[PromptCase]:
    if wanted is None:
        return cases
    by_id = {case.case_id: case for case in cases}
    unknown = [case_id for case_id in wanted if case_id not in by_id]
    if unknown:
        raise SystemExit(f"unknown case ids: {unknown}")
    if len(set(wanted)) != len(wanted):
        raise SystemExit("duplicate case ids in --cases")
    return [by_id[case_id] for case_id in wanted]


def describe(ledger, units_limit: int) -> dict[str, object]:
    from image_correction.generation_planning import is_trusted_generation_ledger, planner_evidence
    from image_correction.prompt_segments import excerpt_units

    return {
        "ledger_status": ledger.status.value,
        "coverage_verdict": ledger.coverage_verdict.value,
        "trusted": is_trusted_generation_ledger(ledger),
        "requirement_count": len(ledger.requirements),
        "kinds": sorted({item.kind.value for item in ledger.requirements}),
        "excerpts": [item.source.excerpt for item in ledger.requirements],
        "non_atomic_excerpts": sum(
            excerpt_units(item.source.excerpt) > units_limit for item in ledger.requirements
        ),
        "diagnostics": [
            {"code": item.code, "blocking": getattr(item, "blocking", None)}
            for item in ledger.diagnostics
        ],
        "evidence": planner_evidence(ledger),
    }


def detail_view(prompt: str, evidence: dict[str, object]) -> list[dict[str, object]]:
    """Read the offsets of every attempt's detail against the case prompt (diagnostic only).

    The job record keeps offsets, never text; this view slices the prompt this script already
    holds, so a failed attempt shows which words each issue, item and uncovered run named.
    """

    def text(item: dict[str, object]) -> str | None:
        start, end = item.get("start"), item.get("end")
        if isinstance(start, int) and isinstance(end, int):
            return prompt[start:end]
        return None

    views: list[dict[str, object]] = []
    for attempt in evidence.get("attempts", []):  # type: ignore[attr-defined]
        detail = attempt.get("detail")
        view: dict[str, object] = {
            "index": attempt["index"],
            "label": attempt["label"],
            "outcome": attempt["outcome"],
        }
        if detail is not None:
            view["issues"] = [
                {
                    "code": i["code"],
                    "blocking": i["blocking"],
                    "item": i.get("item"),
                    "text": text(i),
                }
                for i in detail["issues"]
            ]
            view["items"] = [
                {
                    "index": i["index"],
                    "kind": i["kind"],
                    "text": text(i),
                    "unlocated_length": i.get("excerpt_length"),
                    "change_kind": i.get("change_kind"),
                    "requested_edit": i.get("requested_edit", False),
                    "depends_on": i.get("depends_on"),
                    "duplicate_of": i.get("duplicate_of"),
                }
                for i in detail["items"]
            ]
            view["uncovered"] = [text(i) for i in detail["uncovered"]]
            view["truncation"] = detail.get("truncation")
        views.append(view)
    return views


async def plan_case(runtime, case: PromptCase, data_root: Path, request_id: str, allow_cloud: bool):
    from PIL import Image

    from image_correction.generation_planning import plan_generation_prompt
    from image_correction.production_prompt_formats import build_verified_prompt_envelope
    from image_correction.prompts import PromptRole
    from image_correction.requirement_planner import PlannerImage, RequirementPlanningInvocation

    if case.flow == "generation":
        return await plan_generation_prompt(
            runtime.planner,
            request_id=request_id,
            original_prompt=case.text,
            allow_cloud=allow_cloud,
            escalation_job_id=request_id,
        )
    assert case.source_image is not None
    path = require_inside(data_root, data_root / case.source_image)
    data = path.read_bytes()
    with Image.open(path) as opened:
        width, height = opened.size
    invocation = RequirementPlanningInvocation(
        request_id=request_id,
        escalation_job_id=request_id,
        allow_cloud=allow_cloud,
        original_prompt=build_verified_prompt_envelope(
            request_id=request_id, role=PromptRole.ORIGINAL, raw_content=case.text, evidence=None
        ),
        enhanced_prompt=None,
        # A planner-only measurement has no job kind (decision 561): the fold stays off.
        edit_instruction=False,
        source_image=PlannerImage(
            image_id=f"{request_id}-source",
            sha256=sha256_bytes(data),
            media_type=_MEDIA_TYPES[path.suffix.lower()],
            width=width,
            height=height,
            data=data,
        ),
    )
    return (await runtime.planner.plan(invocation)).ledger


async def run(args: argparse.Namespace) -> int:
    root = args.project_root.resolve(strict=True)
    data_root = require_inside(root, args.data_root)
    out = require_inside(root, args.out)
    ledger_path = require_inside(root, args.claude_ledger)

    import image_correction
    from image_correction.config import load_runtime_settings
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.vlm_arm import vlm_arm_from_settings

    resolved = load_runtime_settings(require_inside(root, args.profile), root)
    settings = resolved.settings
    planner_settings = settings.requirement_planner
    if planner_settings is None or not planner_settings.enabled:
        raise SystemExit("the profile has no enabled requirement planner")
    claude = settings.claude
    ledger_settings = None if claude is None else claude.ledger
    claude_primary = bool(claude and claude.enabled and claude.roles.planner_primary.enabled)
    if args.route == "local":
        if claude_primary:
            raise SystemExit("route local needs a profile whose primary planner is the local VLM")
        allow_cloud = False
    else:
        if not claude_primary or not settings.policy.allow_cloud:
            raise SystemExit(
                "route claude needs claude.roles.planner_primary and policy.allow_cloud"
            )
        if claude.roles.planner_primary.repair_attempts != 0:
            raise SystemExit("route claude must make exactly one call per case (repair_attempts 0)")
        allow_cloud = True
    if args.concurrency > planner_settings.max_concurrent_requests:
        raise SystemExit("--concurrency exceeds requirement_planner.max_concurrent_requests")

    cases = select_cases(load_prompt_set(data_root), args.cases)
    stamp = out.name
    report: dict[str, object] = {
        "label": "planner-only measurement, not a qualification",
        "route": args.route,
        "image_correction": str(Path(image_correction.__file__).resolve()),
        "profile": str(args.profile),
        # Decision 412: the VLM arm and role-to-provider table of the profile that ran.
        "vlm_arm": vlm_arm_from_settings(settings).as_record(),
        "allow_cloud": allow_cloud,
        "concurrency": args.concurrency,
        "include_source_image": planner_settings.include_source_image,
        "max_atomic_excerpt_units": planner_settings.max_atomic_excerpt_units,
        "model": claude.model_id if args.route == "claude" else settings.vision.model_alias,
        "ledger_counts_before": ledger_counts(ledger_path, ledger_settings),
        "cases": [],
    }
    rows: list[dict[str, object]] = []
    for case in cases:
        rows.append(
            {
                "case_id": case.case_id,
                "flow": case.flow,
                "prompt": case.text,
                "source_image": case.source_image,
            }
        )
    report["cases"] = rows
    runtime = requirement_audit_runtime_from_settings(resolved)
    gate = asyncio.Semaphore(args.concurrency)
    calls_used = 0
    stop_reason: str | None = None

    async def one(row: dict[str, object], case: PromptCase) -> None:
        nonlocal calls_used, stop_reason
        if case.flow == "edit" and case.source_image is None:
            row["status"] = "not_run"
            row["reason"] = "edit case without a source image (PM answer 4)"
            return
        async with gate:
            if stop_reason is not None:
                row["status"] = "not_run"
                row["reason"] = stop_reason
                return
            before = ledger_counts(ledger_path, ledger_settings)
            if args.route == "claude" and calls_used + 1 > args.max_calls:
                stop_reason = "claude call cap reached"
                row["status"], row["reason"] = "not_run", stop_reason
                return
            begin = time.perf_counter()
            try:
                ledger = await plan_case(
                    runtime, case, data_root, f"a0c-{case.case_id}-{stamp}", allow_cloud
                )
                row["status"] = "planned"
                row.update(describe(ledger, planner_settings.max_atomic_excerpt_units))
                row["detail_view"] = detail_view(case.text, row["evidence"])  # type: ignore[arg-type]
            except Exception as error:  # recorded per case; never retried
                row["status"] = "error"
                row["error"] = f"{type(error).__name__}: {error}"[:600]
            row["seconds"] = round(time.perf_counter() - begin, 3)
            after = ledger_counts(ledger_path, ledger_settings)
            row["claude_calls"] = calls_between(before, after)
            calls_used += row["claude_calls"]  # type: ignore[operator]
            if args.route == "local" and row["claude_calls"]:
                stop_reason = "a cloud call was recorded on the local route"
            print(case.case_id, row["status"], row.get("trusted"), row["seconds"], flush=True)

    sampler = GpuSampler(args.gpu_sample_seconds)
    report["gpu_before"] = sampler.sample_once()
    started = time.perf_counter()
    try:
        with sampler:
            if args.route == "claude":
                for row, case in zip(rows, cases, strict=True):
                    await one(row, case)
            else:
                await asyncio.gather(
                    *(one(row, case) for row, case in zip(rows, cases, strict=True))
                )
    finally:
        await runtime.aclose()
        report["wall_seconds"] = round(time.perf_counter() - started, 3)
        report["gpu"] = sampler.summary()
        report["gpu_after_close"] = sampler.sample_once()
        report["ledger_counts_after"] = ledger_counts(ledger_path, ledger_settings)
        report["claude_calls_total"] = calls_between(
            report["ledger_counts_before"], report["ledger_counts_after"]
        )  # type: ignore[arg-type]
        report["stopped"] = stop_reason
        planned = [row for row in rows if row.get("status") == "planned"]
        report["counts"] = {
            "cases": len(rows),
            "planned": len(planned),
            "trusted": sum(bool(row.get("trusted")) for row in planned),
            "error": sum(row.get("status") == "error" for row in rows),
            "not_run": sum(row.get("status") == "not_run" for row in rows),
        }
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(
            json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n"
        )
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--route", choices=("local", "claude"), required=True)
    parser.add_argument("--cases", nargs="+", help="case ids (required for route claude)")
    parser.add_argument("--max-calls", type=int, default=0, help="route claude: paid-call cap")
    parser.add_argument("--concurrency", type=int, required=True)
    parser.add_argument("--claude-ledger", type=Path, required=True)
    parser.add_argument("--gpu-sample-seconds", type=float, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.concurrency < 1 or args.gpu_sample_seconds <= 0:
        parser.error("--concurrency and --gpu-sample-seconds must be positive")
    if args.route == "claude":
        if not args.cases:
            parser.error("route claude needs --cases")
        if not 1 <= args.max_calls <= TASK_CLAUDE_CALL_CEILING:
            parser.error(f"--max-calls must be 1..{TASK_CLAUDE_CALL_CEILING}")
        if len(args.cases) > args.max_calls:
            parser.error("more cases than --max-calls (one call per case)")
    elif args.max_calls:
        parser.error("route local makes no paid call; omit --max-calls")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
