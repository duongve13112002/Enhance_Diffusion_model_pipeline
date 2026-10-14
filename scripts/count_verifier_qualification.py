"""Count-verifier qualification runner (R-073, R-253, R-110, R-256; R3-COUNT-VERIFIER-QUAL).

``digest``
    Validate a labelled count set (``count-verifier-set/1``) and print its canonical digest,
    which the user registers as ``count_verification.qualification.set_sha256`` once every
    true count is confirmed. The zero-digest example set is refused.
``run``
    Run every claim of the registered set once through the configured count route
    (``--route`` must equal ``count_verification.route``; this build qualifies ``vlm``, the
    Qwen ``VisualVerifier.verify_live``, and ``claude``, one labelled ``primary_count_route``
    Claude call per claim) and write the hash-bound ``/2`` report to a new file under
    ``runs/``. Prints one JSON line with the report path, its ``report_sha256``, the verdict
    and the run's false-attestation count. Requires ``--confirm-live``.
    ``claude`` (pre-mortem Flaw 4): before the first call the whole batch is priced against
    the escalation ledger (rolling-day calls left, API-error stop, monthly USD guard at the
    sum of every call's worst case) and refused unless all of it fits; calls run one at a
    time unless ``--concurrency`` says otherwise; any refused call stops the run.

Exit codes: 0 written and passed; 1 written and failed; 2 refused or stopped (nothing
written). The script never reads ``.secrets/``; the ``claude`` route's project Python loads
the configured key at call time only. Evidence class: ``gpu_live`` (``vlm``) or
``cloud_live`` (``claude``) only when ``run`` actually reaches the configured counter.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.count_qualification import CountVerifier
    from image_correction.visual_verifier import VisualVerificationRequest


def _refused(error: Exception) -> int:
    print(json.dumps({"status": "refused", "error": str(error)}), file=sys.stderr)
    return 2


def command_digest(args: argparse.Namespace) -> int:
    from image_correction.count_qualification import CountQualificationError, load_set, set_digest
    from image_correction.paths import ProjectPaths

    try:
        count_set = load_set(ProjectPaths(args.project_root), args.set)
        summary = {
            "set_id": count_set.set_id,
            "set_sha256": set_digest(count_set),
            "cases": len(count_set.cases),
            "trials": len(count_set.trials()),
        }
    except (CountQualificationError, ValueError) as error:
        return _refused(error)
    print(json.dumps(summary))
    return 0


def _claude_reader(
    resolved: ResolvedRuntimeSettings, set_sha256: str
) -> tuple[CountVerifier, Callable[[tuple[VisualVerificationRequest, ...]], None]]:
    """The claude counter and its whole-batch budget preflight (pre-mortem Flaw 4)."""

    from image_correction.claude_count_route import claude_count_reader_from_settings
    from image_correction.count_qualification import CountQualificationError

    # One ledger job per trial, so the per-job cap holds per trial (decision 316(3)).
    reader = claude_count_reader_from_settings(
        resolved, job_id_of=lambda request: f"count-qual.{set_sha256[:12]}.{request.request_id}"
    )

    def preflight(requests: tuple[VisualVerificationRequest, ...]) -> None:
        capacity = reader.batch_capacity(requests)
        if capacity.refusal is not None:
            raise CountQualificationError(
                "the Claude budget cannot run the whole batch before its first call: "
                + json.dumps(capacity.as_record(), sort_keys=True)
            )
        print(json.dumps({"preflight": capacity.as_record()}, sort_keys=True), file=sys.stderr)

    return reader, preflight


def command_run(args: argparse.Namespace) -> int:
    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.count_qualification import (
        MAX_CONCURRENCY,
        REPORT_DIRECTORIES,
        CountQualificationError,
        load_set,
        route_identity,
        run_qualification,
        write_report,
    )
    from image_correction.visual_composition import qwen_visual_verifier_from_settings

    if not args.confirm_live:
        return _refused(ValueError("run makes live verifier calls; pass --confirm-live"))
    close: Callable[[], None] | None = None
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        output = resolved.project_paths.resolve(
            args.output, approved_directories=REPORT_DIRECTORIES
        )
        if output.exists():
            raise CountQualificationError("the output report already exists")
        count_set = load_set(resolved.project_paths, args.set)
        # R-256: the operator names the route; it must be the profile's, never substituted.
        block = resolved.settings.count_verification
        configured = None if block is None else block.route
        if args.route != configured:
            raise CountQualificationError(
                f"--route {args.route} is not the configured count_verification.route {configured}"
            )
        # Paid route: one call in flight by default (pre-mortem Flaw 4), so a refusal stops
        # the run with nothing else in flight; a local route names its concurrency.
        concurrency = args.concurrency
        if concurrency is None:
            if args.route != "claude":
                raise CountQualificationError(f"--concurrency (1..{MAX_CONCURRENCY}) is required")
            concurrency = 1
        # Refuses an unqualifiable route by name before any server starts.
        route_identity(resolved.settings)
        preflight = None
        verifier: CountVerifier
        if args.route == "claude":
            qualification = block.qualification if block is not None else None
            if qualification is None:
                raise CountQualificationError("count_verification.qualification is not configured")
            verifier, preflight = _claude_reader(resolved, qualification.set_sha256)
        else:
            verifier, transport = qwen_visual_verifier_from_settings(resolved)
            close = transport.close
    except (CountQualificationError, ConfigurationError, ClaudeSetupError, ValueError) as error:
        return _refused(error)
    try:
        report = asyncio.run(
            run_qualification(
                resolved.settings,
                resolved.project_paths,
                count_set,
                verifier,
                concurrency=concurrency,
                preflight=preflight,
            )
        )
        digest = write_report(report, output)
    except (CountQualificationError, ClaudeSetupError, ValueError) as error:
        return _refused(error)
    finally:
        if close is not None:
            close()
    print(
        json.dumps(
            {
                "status": "passed" if report.passed else "failed",
                "report_path": output.relative_to(resolved.project_paths.root).as_posix(),
                "report_sha256": digest,
                "images": report.summary.images,
                "trials": report.summary.trials,
                "measured_request": report.summary.measured_request,
                "false_attestations": report.summary.false_attestations,
                "false_attestation_upper_bound": report.summary.false_attestation_upper_bound,
            }
        )
    )
    return 0 if report.passed else 1


def _parser() -> argparse.ArgumentParser:
    from image_correction.count_qualification import REPORT_ROUTE_KINDS

    # --project-root is accepted before or after the subcommand. SUPPRESS keeps a subparser
    # from overwriting a value given before it with its own default; main requires it.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--project-root", type=Path, default=argparse.SUPPRESS)
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").split("\n", 1)[0], parents=[shared]
    )
    commands = parser.add_subparsers(dest="command", required=True)
    digest = commands.add_parser(
        "digest", parents=[shared], help="validate a count set and print its digest"
    )
    digest.add_argument("--set", required=True, help="project-relative set file")
    digest.set_defaults(handler=command_digest)
    run = commands.add_parser("run", parents=[shared], help="qualify the configured verifier route")
    run.add_argument("--config", required=True, help="project-relative profile under configs/")
    run.add_argument(
        "--route",
        required=True,
        choices=REPORT_ROUTE_KINDS,
        help="the profile's count_verification.route (this build qualifies vlm and claude)",
    )
    run.add_argument("--set", required=True, help="project-relative registered set file")
    run.add_argument("--output", required=True, help="new report file under runs/")
    run.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help="calls in flight (1..64); required for local routes, default 1 for claude",
    )
    run.add_argument("--confirm-live", action="store_true")
    run.set_defaults(handler=command_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if getattr(args, "project_root", None) is None:
        parser.error("the following arguments are required: --project-root")
    handler = args.handler
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
