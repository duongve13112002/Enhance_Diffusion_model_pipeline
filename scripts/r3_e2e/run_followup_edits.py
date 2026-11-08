"""Run the follow-up edit half of the generate+edit flow (live; decision 460, gap G13).

The first half is a generation plan run in HTTP mode against ``correction-serve`` with the
automatic correction on (``run_generation_e2e.py --service-client``). This script takes that
run's delivered images, builds an ``r3-e2e-edit-plan/1`` whose sources are exactly those
deliverables (with their recomputed SHA-256), and runs it through the existing edit driver, so
the follow-up edit uses the same service, evidence files, deadlines and refusals as any edit run.

A job whose first half did not complete with a verified deliverable is ``generation_failed``:
its follow-up is not run and the job stays in every denominator. The report adds, per job,
generation seconds + follow-up seconds against the flow target (40 s, decision 461) and each
step against the 1 min step limit, separately from the safety deadlines of the plan.

Exit codes: 0 every job completed; 1 at least one job did not complete (report written);
2 a refusal; 3 a service error class (as the driver).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from image_correction.config import ConfigurationError
from image_correction.followup_edit_plan import (
    FollowupPlan,
    FollowupPlanError,
    GenerationOutcome,
    build_edit_plan,
    followup_report,
    parse_followup_plan,
    read_generation_outcomes,
    require_generation_cases,
)
from image_correction.gpu_preflight import RunBinding, add_preflight_argument, enforce_preflight
from image_correction.paths import ProjectPathError, ProjectPaths

# Protocol-bound: the same limit as the plan reader.
MAX_PLAN_BYTES = 1_048_576
UNFROZEN_PROPOSAL_MARKER = "proposal-unfrozen"
# Protocol-bound: the same run-id grammar as the edit driver (a folder name, never a path).
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_DRIVER_FILE = "run_generation_e2e.py"
_DRIVER_MODULE = "r3_e2e_run_generation_e2e"


class FollowupError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _driver() -> ModuleType:
    """The edit driver, loaded from the sibling file (scripts are self-contained, not packages)."""

    existing = sys.modules.get(_DRIVER_MODULE)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(
        _DRIVER_MODULE, Path(__file__).resolve().with_name(_DRIVER_FILE)
    )
    if spec is None or spec.loader is None:
        raise FollowupError("driver_unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_DRIVER_MODULE] = module
    spec.loader.exec_module(module)
    return module


def read_followup_plan(paths: ProjectPaths, plan_path: Path) -> FollowupPlan:
    if UNFROZEN_PROPOSAL_MARKER in plan_path.name.casefold():
        raise FollowupError("plan_unfrozen_proposal")
    try:
        target = paths.resolve(
            plan_path,
            approved_directories={"configs", "data", "runs", ".tmp"},
            require_exists=True,
        )
        with target.open("rb") as handle:
            data = handle.read(MAX_PLAN_BYTES + 1)
    except ProjectPathError:
        raise FollowupError("plan_path_refused") from None
    except OSError:
        raise FollowupError("plan_unreadable") from None
    try:
        return parse_followup_plan(data)
    except FollowupPlanError as error:
        raise FollowupError(error.code) from None


def prepare(
    paths: ProjectPaths, plan_path: Path, generation_run: str, run_id: str
) -> tuple[FollowupPlan, dict[str, GenerationOutcome], Path | None]:
    """Everything that needs no model: the plan, the first-half outcomes and the edit plan.

    Returns the follow-up plan, the outcomes and the path the bound edit plan was written to
    (``None`` when no job is usable)."""

    for name in (generation_run, run_id):
        if _RUN_ID.fullmatch(name) is None:
            raise FollowupError("run_id_invalid")
    plan = read_followup_plan(paths, plan_path)
    driver = _driver()
    try:
        generation, _ = driver.read_plan(paths, Path(plan.generation_plan))
    except driver.E2EError as error:
        raise FollowupError(f"generation_plan_{error.code}") from None
    if generation.edit is not None:
        raise FollowupError("generation_plan_is_an_edit_plan")
    try:
        require_generation_cases(plan, [case.case_id for case in generation.cases])
        run_dir = (
            paths.resolve(generation.output_root, approved_directories={"runs"}) / generation_run
        )
    except ProjectPathError:
        raise FollowupError("generation_run_refused") from None
    except FollowupPlanError as error:
        raise FollowupError(error.code) from None
    if not run_dir.is_dir():
        raise FollowupError("generation_run_missing")
    outcomes = read_generation_outcomes(run_dir, paths.root, plan.case_ids)
    document = build_edit_plan(plan, outcomes)
    bound: Path | None = None
    if document is not None:
        try:
            output = paths.resolve(plan.raw["output_root"], approved_directories={"runs"})
        except ProjectPathError:
            raise FollowupError("output_root_refused") from None
        output.mkdir(parents=True, exist_ok=True)
        bound = output / f"{run_id}.plan.json"
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        try:
            with bound.open("xb") as handle:
                handle.write(text.encode("utf-8"))
        except FileExistsError:
            raise FollowupError("bound_plan_exists") from None
    return plan, outcomes, bound


def _edit_rows(paths: ProjectPaths, plan: FollowupPlan, run_id: str) -> dict[str, dict[str, Any]]:
    """The terminal record of every follow-up job the edit driver ran."""

    root = paths.resolve(plan.raw["output_root"], approved_directories={"runs"}) / run_id
    rows: dict[str, dict[str, Any]] = {}
    for case_id in plan.case_ids:
        try:
            with (root / case_id / "terminal.json").open("rb") as handle:
                data = handle.read(4_194_304 + 1)
            document = json.loads(data.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(document, dict):
            rows[case_id] = document
    return rows


def write_report(
    paths: ProjectPaths, plan: FollowupPlan, report: dict[str, Any], run_id: str
) -> Path:
    output = paths.resolve(plan.raw["output_root"], approved_directories={"runs"})
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{run_id}.followup-report.json"
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    try:
        with target.open("xb") as handle:
            handle.write(text.encode("utf-8"))
    except FileExistsError:
        raise FollowupError("report_exists") from None
    return target


def run(args: argparse.Namespace, run_id: str) -> tuple[int, dict[str, Any]]:
    paths = ProjectPaths(args.project_root)
    plan, outcomes, bound = prepare(paths, args.plan, args.generation_run, run_id)
    edit_code = 0
    if bound is not None:
        try:
            profile = paths.resolve(
                args.config, approved_directories={"configs"}, require_exists=True
            )
            run_dir = paths.resolve(plan.raw["output_root"], approved_directories={"runs"}) / run_id
        except ProjectPathError:
            raise FollowupError("preflight_binding_refused") from None
        driver = _driver()
        try:
            driver.verdict_gate_refusal(
                paths,
                args.verdict_gate,
                output_root=plan.raw["output_root"],
                run_id=run_id,
                runtime_profile=profile,
            )
        except driver.E2EError as error:
            raise FollowupError(error.code) from None
        refused = enforce_preflight(
            paths.root,
            args.preflight_profile,
            RunBinding(
                "r3_e2e_generation",
                (profile.relative_to(paths.root).as_posix(),),
                (run_dir.relative_to(paths.root).as_posix(),),
            ),
        )
        if refused is not None:
            raise FollowupError("gpu_preflight_failed")
        try:
            edit_code, _ = asyncio.run(
                driver.run_live(
                    project_root=args.project_root,
                    config_path=args.config,
                    plan_path=bound.relative_to(paths.root),
                    run_id=run_id,
                    gpu_probe_timeout_seconds=args.gpu_probe_timeout_seconds,
                )
            )
        except driver.E2EError as error:
            raise FollowupError(error.code) from None
    report = followup_report(plan, outcomes, _edit_rows(paths, plan, run_id) if bound else {})
    report["generation_run"] = args.generation_run
    report["edit_driver_exit_code"] = edit_code
    write_report(paths, plan, report, run_id)
    complete = report["completed"] == report["jobs"] and edit_code == 0
    return (0 if complete else 1), report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument(
        "--config", type=Path, required=True, help="edit runtime profile under configs/"
    )
    parser.add_argument("--plan", type=Path, required=True, help="r3-e2e-followup-edit-plan/1 file")
    parser.add_argument("--gpu-probe-timeout-seconds", type=float, required=True)
    parser.add_argument(
        "--generation-run",
        required=True,
        help="run id of the finished first half (a folder under the generation plan's output_root)",
    )
    parser.add_argument("--run-id", default=None, help="evidence folder name (default: UTC stamp)")
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="required: the run starts real model stages",
    )
    parser.add_argument(
        "--verdict-gate",
        type=Path,
        required=True,
        help="verdict-gate YAML under configs/ (see run_generation_e2e.py --verdict-gate)",
    )
    add_preflight_argument(parser)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if not args.confirm_live:
            raise FollowupError("confirm_live_required")
        run_id = args.run_id or datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        code, report = run(args, run_id)
    except FollowupError as error:
        print(json.dumps({"status": "failed", "reason": error.code}))
        return 2
    except (ConfigurationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "followup_setup"}))
        return 2
    except RuntimeError as error:
        print(json.dumps({"status": "error", "error_class": type(error).__name__}))
        return 3
    print(json.dumps({key: report[key] for key in report if key != "rows"}, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
