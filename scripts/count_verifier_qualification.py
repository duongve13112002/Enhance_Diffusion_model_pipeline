"""Count-verifier qualification runner (R-073, R-253, R-110, R-256; R3-COUNT-VERIFIER-QUAL).

``digest``
    Validate a labelled count set (``count-verifier-set/1``, or ``/2`` with accepted
    alternative counts) and print its canonical digest,
    which the user registers as ``count_verification.qualification.set_sha256`` once every
    true count is confirmed. The zero-digest example set is refused.
``run``
    Run every claim of the registered set once through the configured count route
    (``--route`` must equal ``count_verification.route``; this build qualifies ``vlm``, the
    Qwen ``VisualVerifier.verify_live``; ``claude``, one labelled ``primary_count_route``
    Claude call per claim; ``gemini``, one ledger-budgeted ``count`` stage call of the
    ``gemini_vlm`` window per claim; and ``sam``, SAM 3 counts of each claim's English concept) and
    write the hash-bound ``/2`` report to a new file under ``runs/``. Prints one JSON line
    with the report path, its ``report_sha256``, the verdict and the run's false-attestation
    count. Requires ``--confirm-live``.
    ``sam`` (design 4a, 6): first the configured local VLM converts every non-English
    entity to its English concept and is stopped; then SAM counts each concept once per
    image through the configured segmentation service (which loads SAM on demand), with
    ``--concurrency`` images in flight.
    ``claude`` (pre-mortem Flaw 4): before the first call the whole batch is priced against
    the escalation ledger (rolling-day calls left, API-error stop, monthly USD guard at the
    sum of every call's worst case) and refused unless all of it fits; calls run one at a
    time unless ``--concurrency`` says otherwise; any refused call stops the run.
``combine``
    Route ``agreement`` (design 5, 6): build the agreement report from the two member
    reports (``--member-report``, once per member, under ``runs/``) without any call. Each
    member report must be on the registered set with the profile's thresholds and a route
    equal to the member's configured identity. Prints the same JSON line as ``run``.
``rescore``
    Decision 326: reuse a report's readings on the ``count-verifier-set/2`` set built from
    its ``/1`` set (accepted alternative counts), without any call or profile. Refused unless
    the new set without its alternatives is exactly the report's set. Each row keeps its
    reading; its flags, the summary and the verdict are re-derived; the new report keeps the
    route and names the source report (``rescored_from``: path, digest, set digest). A
    rescored report binds under ``use: attest`` exactly as a live one: its route must equal
    the configured route. Prints the same JSON line as ``run``.

Exit codes: 0 written and passed; 1 written and failed; 2 refused or stopped (nothing
written). The script never reads ``.secrets/``; the ``claude`` route's project Python loads
the configured key at call time only. Evidence class: ``gpu_live`` (``vlm``, ``sam``) or
``cloud_live`` (``claude``) only when ``run`` actually reaches the configured counter.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.count_qualification import CountQualificationReport, CountVerifier
    from image_correction.qwen_client import QwenClient
    from image_correction.visual_verifier import VisualVerificationRequest


# The local model artifacts each route loads (the claude route is a cloud call).
_ROUTE_GROUPS: dict[str, tuple[str, ...]] = {
    "vlm": ("vlm_qwen_gguf",),
    "sam": ("sam3", "vlm_qwen_gguf"),
    "claude": (),
    "gemini": (),
}


def _refused(error: Exception) -> int:
    print(json.dumps({"status": "refused", "error": str(error)}), file=sys.stderr)
    return 2


def command_digest(args: argparse.Namespace) -> int:
    from image_correction.count_qualification import CountQualificationError, load_set, set_digest
    from image_correction.language_tables import configure_language_data_root
    from image_correction.paths import ProjectPaths

    try:
        # The claim grammars read this project's language tables (no profile is loaded here).
        configure_language_data_root(args.project_root)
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

    # One ledger job per trial and run, so the per-job cap holds per trial and a rerun of the
    # same set (after an interruption, or another day) never reuses a call id (review F1).
    run_id = secrets.token_hex(6)
    reader = claude_count_reader_from_settings(
        resolved,
        job_id_of=lambda request: f"count-qual.{set_sha256[:12]}.{run_id}.{request.request_id}",
    )

    def preflight(requests: tuple[VisualVerificationRequest, ...]) -> None:
        capacity = reader.batch_capacity(requests)
        if capacity.refusal is not None:
            raise CountQualificationError(
                "the Claude budget cannot run the whole batch before its first call: "
                + json.dumps(capacity.as_record(), sort_keys=True)
            )
        record = {"preflight": capacity.as_record(), "run_id": run_id}
        print(json.dumps(record, sort_keys=True), file=sys.stderr)

    return reader, preflight


def _gemini_reader(
    resolved: ResolvedRuntimeSettings, set_sha256: str
) -> tuple[CountVerifier, Callable[[tuple[VisualVerificationRequest, ...]], None]]:
    """The gemini counter and its whole-batch preflight (decision 555 part 1A).

    Read-only and advisory: every claim must be on the pinned job manifest (else its call is
    refused at admission) and the window, day, stage and USD caps must hold the whole batch;
    each call's reservation stays authoritative.
    """

    from image_correction.count_qualification import CountQualificationError
    from image_correction.gemini_count_route import gemini_count_reader_from_settings

    run_id = secrets.token_hex(6)
    reader = gemini_count_reader_from_settings(
        resolved,
        job_id_of=lambda request: f"count-qual.{set_sha256[:12]}.{run_id}.{request.request_id}",
    )

    def preflight(requests: tuple[VisualVerificationRequest, ...]) -> None:
        missing = reader.unregistered(requests)
        if missing:
            raise CountQualificationError(
                f"{len(missing)} claim(s) are not on the pinned gemini job manifest, "
                f"first: {missing[0]}"
            )
        capacity = reader.batch_capacity(requests)
        if capacity.refusal is not None:
            raise CountQualificationError(
                "the Gemini window cannot run the whole batch before its first call: "
                + json.dumps(capacity.as_record(), sort_keys=True)
            )
        record = {"preflight": capacity.as_record(), "run_id": run_id}
        print(json.dumps(record, sort_keys=True), file=sys.stderr)

    return reader, preflight


def _concept_client(
    resolved: ResolvedRuntimeSettings,
) -> Callable[[], AbstractContextManager[QwenClient]]:
    """The verification VLM for the sam route's English concepts; the context owns it.

    A managed-local VLM is started for the concept phase and stopped on exit, before SAM
    takes the GPU (one heavy model at a time, design 4a). Production jobs use the same
    context (``count_source_counter.verification_client_context``).
    """

    from image_correction.count_source_counter import verification_client_context
    from image_correction.vlm_provider_ids import PROVIDER_LOCAL

    block = resolved.settings.count_verification
    sam = None if block is None else block.sam
    if sam is not None and sam.concept_provider_id not in {None, PROVIDER_LOCAL}:
        # The route identity names the cloud translator, so a library caller can qualify it with
        # a bound client; this CLI has no registered qualification job to bind one to yet.
        raise ValueError(
            "this script runs the local concept provider only: a cloud concept call needs a "
            "registered qualification job (open question, decision 564 point 5)"
        )
    return verification_client_context(resolved)


def _run_sam(
    resolved: ResolvedRuntimeSettings, count_set: object, concurrency: int
) -> CountQualificationReport:
    from image_correction.correction_production import _support_preview_executor
    from image_correction.count_qualification import CountVerifierSet, run_sam_qualification

    if not isinstance(count_set, CountVerifierSet):
        raise ValueError("the count set is invalid")
    return asyncio.run(
        run_sam_qualification(
            resolved.settings,
            resolved.project_paths,
            count_set,
            concept_client=_concept_client(resolved),
            # The configured segmentation service, one client per request (SAM on demand).
            sam_executor=_support_preview_executor(resolved),
            concurrency=concurrency,
            owner_run_id=f"count-qual-sam.{secrets.token_hex(6)}",
        )
    )


def command_run(args: argparse.Namespace) -> int:
    from image_correction.claude_call_ledger import ClaudeLedgerError
    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.count_qualification import (
        REPORT_DIRECTORIES,
        CountQualificationError,
        load_set,
        route_identity,
        run_qualification,
        write_report,
    )
    from image_correction.gpu_preflight import RunBinding, enforce_preflight, runtime_gpu_ids
    from image_correction.visual_composition import qwen_visual_verifier_from_settings
    from image_correction.vlm_providers import ProviderSetupError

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
        # Step 1 of every GPU run (decision 337(2)): before any server start or paid call.
        # The GPUs are the profile's own managed sections for the route's groups.
        route_groups = _ROUTE_GROUPS.get(args.route, ())
        refused = enforce_preflight(
            args.project_root,
            args.preflight_profile,
            RunBinding(
                "count_verifier_qualification",
                (args.config,),
                (args.output,),
                groups=route_groups,  # type: ignore[arg-type]
                gpu_ids=runtime_gpu_ids(args.project_root, (args.config,), route_groups),
            ),
        )
        if refused is not None:
            return refused
        # Paid route: one call in flight by default (pre-mortem Flaw 4), so a refusal stops
        # the run with nothing else in flight; a local route names its concurrency.
        concurrency = args.concurrency
        if concurrency is None:
            if args.route not in ("claude", "gemini"):
                raise CountQualificationError("--concurrency (at least 1) is required")
            concurrency = 1
        # Refuses an unqualifiable route by name before any server starts.
        route_identity(resolved.settings)
        preflight = None
        verifier: CountVerifier
        if args.route in ("claude", "gemini"):
            qualification = block.qualification if block is not None else None
            if qualification is None:
                raise CountQualificationError("count_verification.qualification is not configured")
            verifier, preflight = (
                _claude_reader(resolved, qualification.set_sha256)
                if args.route == "claude"
                else _gemini_reader(resolved, qualification.set_sha256)
            )
        elif args.route != "sam":
            verifier, transport = qwen_visual_verifier_from_settings(resolved)
            close = transport.close
    except (
        CountQualificationError,
        ConfigurationError,
        ClaudeSetupError,
        ClaudeLedgerError,
        ProviderSetupError,
        ValueError,
    ) as error:
        return _refused(error)
    try:
        if args.route == "sam":
            report = _run_sam(resolved, count_set, concurrency)
        else:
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
    except (
        CountQualificationError,
        ClaudeSetupError,
        ClaudeLedgerError,
        ProviderSetupError,
        ValueError,
    ) as error:
        return _refused(error)
    finally:
        if close is not None:
            close()
    _print_report(report, output.relative_to(resolved.project_paths.root).as_posix(), digest)
    return 0 if report.passed else 1


def command_combine(args: argparse.Namespace) -> int:
    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.count_qualification import (
        REPORT_DIRECTORIES,
        CountQualificationError,
        combine_agreement,
        load_set,
        read_member_report,
        write_report,
    )

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        output = resolved.project_paths.resolve(
            args.output, approved_directories=REPORT_DIRECTORIES
        )
        if output.exists():
            raise CountQualificationError("the output report already exists")
        count_set = load_set(resolved.project_paths, args.set)
        members = [read_member_report(resolved.project_paths, item) for item in args.member_report]
        report = combine_agreement(resolved.settings, count_set, members)
        digest = write_report(report, output)
    except (CountQualificationError, ConfigurationError, ValueError) as error:
        return _refused(error)
    _print_report(report, output.relative_to(resolved.project_paths.root).as_posix(), digest)
    return 0 if report.passed else 1


def command_rescore(args: argparse.Namespace) -> int:
    from image_correction.count_qualification import (
        REPORT_DIRECTORIES,
        CountQualificationError,
        load_set,
        read_member_report,
        rescore_report,
        write_report,
    )
    from image_correction.language_tables import configure_language_data_root
    from image_correction.paths import ProjectPathError, ProjectPaths

    try:
        # The claim grammars read this project's language tables (no profile is loaded here).
        configure_language_data_root(args.project_root)
        paths = ProjectPaths(args.project_root)
        output = paths.resolve(args.output, approved_directories=REPORT_DIRECTORIES)
        if output.exists():
            raise CountQualificationError("the output report already exists")
        source_path = paths.resolve(
            args.report, approved_directories=REPORT_DIRECTORIES, require_exists=True
        )
        source, source_sha256 = read_member_report(paths, source_path, label="source report")
        report = rescore_report(
            source,
            source_path=source_path.relative_to(paths.root).as_posix(),
            source_sha256=source_sha256,
            count_set=load_set(paths, args.set),
        )
        digest = write_report(report, output)
    except (CountQualificationError, ProjectPathError, ValueError) as error:
        return _refused(error)
    _print_report(report, output.relative_to(paths.root).as_posix(), digest)
    return 0 if report.passed else 1


def _print_report(report: CountQualificationReport, path: str, digest: str) -> None:
    print(
        json.dumps(
            {
                "status": "passed" if report.passed else "failed",
                "report_path": path,
                "report_sha256": digest,
                "images": report.summary.images,
                "trials": report.summary.trials,
                "measured_request": report.summary.measured_request,
                "false_attestations": report.summary.false_attestations,
                "false_attestation_upper_bound": report.summary.false_attestation_upper_bound,
            }
        )
    )


def _parser() -> argparse.ArgumentParser:
    from image_correction.count_qualification import REPORT_ROUTE_KINDS
    from image_correction.gpu_preflight import add_preflight_argument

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
        help="the profile's count_verification.route (run qualifies vlm, claude, gemini, sam)",
    )
    run.add_argument("--set", required=True, help="project-relative registered set file")
    run.add_argument("--output", required=True, help="new report file under runs/")
    run.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help="calls in flight (at least 1); required for local routes, default 1 for cloud",
    )
    run.add_argument("--confirm-live", action="store_true")
    add_preflight_argument(run)
    run.set_defaults(handler=command_run)
    combine = commands.add_parser(
        "combine", parents=[shared], help="build the agreement report from member reports"
    )
    combine.add_argument("--config", required=True, help="project-relative agreement profile")
    combine.add_argument("--set", required=True, help="project-relative registered set file")
    combine.add_argument(
        "--member-report",
        required=True,
        action="append",
        help="a member report under runs/ (once per member)",
    )
    combine.add_argument("--output", required=True, help="new report file under runs/")
    combine.set_defaults(handler=command_combine)
    rescore = commands.add_parser(
        "rescore",
        parents=[shared],
        help="rescore a report's readings on the /2 set built from its set (no call)",
    )
    rescore.add_argument("--report", required=True, help="the source report under runs/")
    rescore.add_argument("--set", required=True, help="project-relative /2 set file")
    rescore.add_argument("--output", required=True, help="new report file under runs/")
    rescore.set_defaults(handler=command_rescore)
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
