"""Run the WP8 editor comparison one step at a time (R2 P7, plan sections 5-9).

Every step is a separate, resumable command on one create-only run root:

1. ``prepare`` freezes the run from a validated evaluation profile. It verifies every
   fixture byte and runs the evidence-binding and composition checks on each generated
   route profile; any failure refuses the freeze.
2. ``run-phase --phase plan|fork|support-preview|execute|candidate-review --confirm-live``
   runs one live phase with the real owned services, operator CLI and probes.
3. ``ground``, ``import-baseline``, ``select-dilation``, ``seal-families``,
   ``admit-qwen`` and ``seal`` record the gates between phases (decision 131: the Qwen
   phase is admitted only on fresh evidence, after the SDXL/FLUX family seal).
4. ``validate``, ``import-scores``, ``select-pm-sample``, ``report`` and
   ``record-delivery`` validate the sealed run, bind the scores, freeze the PM sample,
   write a new create-only gallery version and record the private publication.

Each command prints one canonical JSON line. Exit 0 is success, 1 a recorded refusal
or a stopped phase, 2 a usage, origin or project-root error. Run it with this
checkout's ``src`` on ``PYTHONPATH``; it refuses another ``image_correction``.

Usage: python scripts/wp8_editor_comparison.py <command> --project-root <root> [...]
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import NoReturn

import image_correction
from image_correction.gpu_preflight import (
    RunBinding,
    add_preflight_argument,
    enforce_preflight,
)
from image_correction.paths import ProjectPathError, resolve_project_path
from image_correction.wp8_contracts import (
    EditorFamily,
    RouteSettings,
    WP8ContractError,
    canonical_json,
)
from image_correction.wp8_evaluation import (
    FrozenRun,
    RouteEvidenceChecker,
    StoredFile,
    WP8EvaluationError,
    admit_qwen,
    load_frozen_run,
    prepare_run,
    read_project_file,
    seal_editor_families,
    seal_run,
    select_dilation,
    validate_run,
)
from image_correction.wp8_live import (
    LIVE_PHASES,
    ReviewerFileInvalidError,
    import_step_baseline,
    load_live_inputs,
    run_ground_phase,
    run_live_phase,
)
from image_correction.wp8_live_io import WP8LiveError
from image_correction.wp8_live_process import production_context
from image_correction.wp8_report import (
    import_scores,
    record_delivery,
    render_report,
    score_import_path,
    select_pm_sample,
)
from image_correction.wp8_residency import preflight_gpu_ids

ROOT = Path(__file__).resolve().parents[1]
# Bounded diagnostic text of one failed evidence check (the checkers already redact).
MAX_EVIDENCE_DETAIL_CHARACTERS = 1_024
# Exit codes of the command protocol.
EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_USAGE = 2


class UsageError(Exception):
    """A command-line, origin or project-root error (exit 2)."""


def require_checkout_source(checkout: Path) -> None:
    """Refuse an ``image_correction`` that is not this checkout's ``src`` package."""

    origin = Path(image_correction.__file__).resolve()
    if not origin.is_relative_to((checkout / "src" / "image_correction").resolve()):
        raise UsageError(f"image_correction is imported from {origin}, not {checkout / 'src'}")


def _load_sibling(checkout: Path, name: str) -> ModuleType:
    """Load one evidence checker script from this checkout by path."""

    path = checkout / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"wp8_evidence_{name}", path)
    if not path.is_file() or spec is None or spec.loader is None:
        raise UsageError(f"evidence checker {name} is missing from {checkout / 'scripts'}")
    module = importlib.util.module_from_spec(spec)
    # Dataclasses resolve their module through sys.modules while the class is built.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _bounded(lines: Sequence[str]) -> str:
    return "; ".join(lines)[:MAX_EVIDENCE_DETAIL_CHARACTERS]


def evidence_checker(
    root: Path,
    *,
    bindings: ModuleType,
    composition: ModuleType,
) -> RouteEvidenceChecker:
    """The real route evidence gate: every binding passes and the profile composes.

    ``bindings`` is ``scripts/verify_evidence_bindings.py`` and ``composition`` is
    ``scripts/check_evidence_composition.py``. Any unbound, missing, mismatched or
    outside binding, any composition failure and any checker error raises
    ``WP8EvaluationError``; the freeze or the Qwen admission records that refusal.
    """

    def check(profile: str) -> Mapping[str, object]:
        try:
            results = bindings.check_profile(root, profile)
        except (ValueError, OSError) as error:
            raise WP8EvaluationError(
                f"evidence bindings of {profile} are unreadable: {str(error)[:200]}"
            ) from error
        failed = [str(item.line()) for item in results if item.failed]
        if failed:
            raise WP8EvaluationError(f"evidence bindings of {profile} fail: {_bounded(failed)}")
        lines: list[str] = []
        try:
            failures = int(composition.check_profile(root, profile, emit=lines.append))
        except Exception as error:  # A profile that does not load fails the gate.
            raise WP8EvaluationError(
                f"evidence composition of {profile} failed: {type(error).__name__}"
            ) from error
        if failures:
            refused = [line for line in lines if " OK " not in line]
            raise WP8EvaluationError(
                f"evidence composition of {profile} fails: {_bounded(refused)}"
            )
        return {
            "bindings": [str(item.line()) for item in results],
            "composition": list(lines),
        }

    return check


def checkout_evidence_checker(checkout: Path, root: Path) -> RouteEvidenceChecker:
    return evidence_checker(
        root,
        bindings=_load_sibling(checkout, "verify_evidence_bindings"),
        composition=_load_sibling(checkout, "check_evidence_composition"),
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _logs_directory(run: FrozenRun, phase: str, now: datetime) -> Path:
    """A new, create-only log directory under the run's configured scratch root."""

    scratch = run.settings.paths.scratch_root_for(run.run_id)
    relative = f"{scratch}/logs/{phase}-{now.strftime('%Y%m%dT%H%M%S%fZ')}"
    try:
        path = resolve_project_path(
            run.store.project_root, relative, approved_directories={".tmp"}, require_exists=False
        )
    except ProjectPathError as error:
        raise WP8EvaluationError("the WP8 scratch root is outside the project .tmp") from error
    try:
        path.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise WP8EvaluationError(f"log directory {relative} already exists") from error
    return path


def _run(root: Path, run_root: str) -> FrozenRun:
    return load_frozen_run(root, run_root)


def _stored(run: FrozenRun, name: str, stored: StoredFile) -> dict[str, object]:
    """One written record as its project-relative path and digest."""

    return {name: run.store.project_relative(stored.relative_path), "sha256": stored.sha256}


def _family(value: str | None) -> EditorFamily | None:
    return None if value is None else EditorFamily(value)


Command = Callable[[argparse.Namespace, Path, Path], Mapping[str, object]]


def cmd_prepare(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    run = prepare_run(
        root,
        args.evaluation_profile,
        args.run_id,
        verify_fixture_bytes=True,
        evidence_checker=checkout_evidence_checker(checkout, root),
        now=_now,
    )
    return {
        "run_id": run.run_id,
        "run_root": run.run_root_relative,
        "freeze_sha256": run.freeze_sha256,
        "rows": len(run.slots),
    }


def _require_preflight(args: argparse.Namespace, root: Path, run: FrozenRun) -> None:
    """Step 1 of every GPU run (decision 337(2)): the CPU preflight, before logs or services.

    The tracked source profiles of the selected routes are checked; the run's generated
    profiles were verified against them when the run was frozen. Logs are create-only and
    timestamped, so no output path is declared.
    """

    family = _family(args.family)
    profiles: list[str] = []
    owners: list[tuple[RouteSettings, str]] = []
    for route in run.settings.active_routes:
        if family is not None and route.family is not family:
            continue
        for candidate in (route.runtime_profile, route.reference_profile):
            if candidate is not None:
                owners.append((route, candidate))
                if candidate not in profiles:
                    profiles.append(candidate)
    refused = enforce_preflight(
        root,
        args.preflight_profile,
        RunBinding(
            "wp8_editor_comparison",
            tuple(profiles),
            groups=("sam3", "editor_local"),
            # Decision 636 / PM Q4: the GPUs of every heavy unit the routes' owned services
            # hold (editor, SAM 3 and correction-serve's managed Qwen replicas).
            gpu_ids=preflight_gpu_ids(root, owners),
        ),
    )
    if refused is not None:
        raise WP8EvaluationError("the GPU preflight failed; the table above names each reason")


def cmd_run_phase(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    del checkout
    if not args.confirm_live:
        raise UsageError("run-phase starts owned services and GPU work; pass --confirm-live")
    run = _run(root, args.run_root)
    _require_preflight(args, root, run)
    inputs = load_live_inputs(run, require_verified_fixtures=True)
    logs = _logs_directory(run, args.phase, _now())
    ctx = production_context(run, inputs, logs=logs)
    result = dict(run_live_phase(run, args.phase, ctx, inputs, family=_family(args.family)))
    result["logs"] = logs.relative_to(root).as_posix()
    return result


def cmd_ground(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    del checkout
    run = _run(root, args.run_root)
    return run_ground_phase(run, load_live_inputs(run, require_verified_fixtures=True))


def cmd_import_baseline(
    args: argparse.Namespace, root: Path, checkout: Path
) -> Mapping[str, object]:
    del checkout
    run = _run(root, args.run_root)
    data = read_project_file(
        root,
        args.baseline_file,
        directories={"runs"},
        max_bytes=run.settings.limits.max_baseline_import_bytes,
    )
    inputs = load_live_inputs(run, require_verified_fixtures=True)
    ctx = production_context(run, inputs, logs=_logs_directory(run, "import-baseline", _now()))
    return _stored(run, "baseline", import_step_baseline(run, ctx, data, now=_now()))


def cmd_select_dilation(
    args: argparse.Namespace, root: Path, checkout: Path
) -> Mapping[str, object]:
    del checkout
    run = _run(root, args.run_root)
    return _stored(run, "dilation_selection", select_dilation(run, now=_now()))


def cmd_seal_families(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    del checkout
    run = _run(root, args.run_root)
    return _stored(run, "family_seal", seal_editor_families(run, now=_now()))


def cmd_admit_qwen(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    record = admit_qwen(
        _run(root, args.run_root),
        evidence_checker=checkout_evidence_checker(checkout, root),
        now=_now(),
    )
    return {
        "status": record["status"],
        "reason_code": record["reason_code"],
        "detail": record.get("detail"),
    }


def cmd_seal(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    del checkout
    run = _run(root, args.run_root)
    return _stored(run, "manifest", seal_run(run, now=_now()))


def cmd_validate(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    del checkout
    return validate_run(root, args.run_root)


def cmd_import_scores(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    del checkout
    run = _run(root, args.run_root)
    data = score_import_path(
        root, args.score_file, max_bytes=run.settings.limits.max_manifest_bytes
    )
    return import_scores(run, data)


def cmd_select_pm_sample(
    args: argparse.Namespace, root: Path, checkout: Path
) -> Mapping[str, object]:
    del checkout
    run = _run(root, args.run_root)
    return _stored(run, "pm_sample", select_pm_sample(run, now=_now()))


def cmd_report(args: argparse.Namespace, root: Path, checkout: Path) -> Mapping[str, object]:
    del checkout
    return render_report(_run(root, args.run_root), now=_now())


def cmd_record_delivery(
    args: argparse.Namespace, root: Path, checkout: Path
) -> Mapping[str, object]:
    del checkout
    run = _run(root, args.run_root)
    stored = record_delivery(run, args.version, args.artifact_url, now=_now())
    return _stored(run, "delivery_receipt", stored)


COMMANDS: Mapping[str, Command] = {
    "prepare": cmd_prepare,
    "run-phase": cmd_run_phase,
    "ground": cmd_ground,
    "import-baseline": cmd_import_baseline,
    "select-dilation": cmd_select_dilation,
    "seal-families": cmd_seal_families,
    "admit-qwen": cmd_admit_qwen,
    "seal": cmd_seal,
    "validate": cmd_validate,
    "import-scores": cmd_import_scores,
    "select-pm-sample": cmd_select_pm_sample,
    "report": cmd_report,
    "record-delivery": cmd_record_delivery,
}


class _Parser(argparse.ArgumentParser):
    """argparse that raises instead of exiting, so every error keeps the JSON protocol."""

    def error(self, message: str) -> NoReturn:
        raise UsageError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="wp8_editor_comparison", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in COMMANDS:
        command = commands.add_parser(name)
        command.add_argument("--project-root", type=Path, required=True)
        if name == "prepare":
            command.add_argument("--evaluation-profile", required=True)
            command.add_argument("--run-id", required=True)
            continue
        command.add_argument("--run-root", required=True)
        if name == "run-phase":
            command.add_argument("--phase", choices=LIVE_PHASES, required=True)
            command.add_argument("--family", choices=[item.value for item in EditorFamily])
            command.add_argument("--confirm-live", action="store_true")
            add_preflight_argument(command)
        elif name == "import-baseline":
            command.add_argument("--baseline-file", required=True)
        elif name == "import-scores":
            command.add_argument("--score-file", required=True)
        elif name == "record-delivery":
            command.add_argument("--version", required=True)
            command.add_argument("--artifact-url", required=True)
    return parser


def _emit(status: str, command: str | None, payload: Mapping[str, object]) -> None:
    line = canonical_json({"status": status, "command": command, **payload}).decode("utf-8")
    print(line.rstrip("\n"), flush=True)


def main(argv: Sequence[str] | None = None, *, checkout: Path = ROOT) -> int:
    command: str | None = None
    try:
        args = build_parser().parse_args(argv)
        command = str(args.command)
        checkout = checkout.resolve()
        require_checkout_source(checkout)
        root = args.project_root.resolve()
        if root != checkout:
            raise UsageError("--project-root must be this checkout")
        result = COMMANDS[command](args, root, checkout)
    except UsageError as error:
        _emit("usage_error", command, {"error": str(error)})
        return EXIT_USAGE
    except (WP8EvaluationError, WP8LiveError, WP8ContractError, ReviewerFileInvalidError) as error:
        _emit("refused", command, {"error_type": type(error).__name__, "error": str(error)})
        return EXIT_REFUSED
    _emit("ok", command, {"result": dict(result)})
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
