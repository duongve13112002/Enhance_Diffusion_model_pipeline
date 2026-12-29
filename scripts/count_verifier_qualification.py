"""Count-verifier qualification runner (R-073, R-253, R-110, R-256; R3-COUNT-VERIFIER-QUAL).

``digest``
    Validate a labelled count set (``count-verifier-set/3``: every claim carries its registered
    kind and expected total; accepted alternative counts are optional) and print its canonical
    digest, which the user registers as ``count_verification.qualification.set_sha256`` once every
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
    ``sam`` with ``count_verification.sam.concept_provider_id`` ``claude`` or ``gemini``
    (decision 564): the cloud provider converts the concepts (ENTITY text only, no image) and
    no local VLM starts. ``--max-concept-calls`` is required: an operator ceiling over every
    call the ledger window books for the set's qualification jobs, so a smoke and a run share it
    (each invocation counts what the earlier ones booked). The run is refused, before the first
    call, unless ``1 + conversions`` fit it and the profile's ``concept_max_calls_per_job``,
    unless the calls already booked plus the run's conversions fit it, unless the provider window
    still holds the run, and unless the pinned arm manifest or window registers the set's
    qualification job (``concept-job``). A set that converts no ENTITY text (every claim exactly
    English) is refused for every sam translator, cloud or local: nothing would be read.
    ``run --concept-smoke`` makes the one smoke call, writes no report and prints the calls the
    ledger booked for it. Whether a Gemini window may be spent is the operator's call; this
    build only runs what the profile and ``--confirm-live`` allow.
    ``claude`` (pre-mortem Flaw 4): before the first call the whole batch is priced against
    the escalation ledger (rolling-day calls left, API-error stop, monthly USD guard at the
    sum of every call's worst case) and refused unless all of it fits; calls run one at a
    time unless ``--concurrency`` says otherwise; any refused call stops the run.
``concept-plan`` / ``concept-job``
    No call, no credential. ``concept-plan`` prints the provider and model, the set's
    conversions K (each one provider call), the profile's per-job cap and the job identity;
    ``concept-job`` prints the ``("edit", original_sha256)`` entry a pinned arm manifest registers
    for the set's qualification job (the manifest itself is the PM's).
``combine``
    Route ``agreement`` (design 5, 6): build the agreement report from the two member
    reports (``--member-report``, once per member, under ``runs/``) without any call. Each
    member report must be on the registered set with the profile's thresholds and a route
    equal to the member's configured identity. Prints the same JSON line as ``run``.
``rescore``
    Decision 326: reuse a report's readings on the ``count-verifier-set/3`` set built from
    its ``/3`` set without alternatives (accepted alternative counts), without any call or
    profile. Refused unless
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
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.count_qualification import CountQualificationReport, CountVerifier
    from image_correction.visual_verifier import VisualVerificationRequest


def _route_groups(resolved: ResolvedRuntimeSettings, route: str) -> tuple[str, ...]:
    """Owned local artifacts of the configured route, never inferred from its name alone."""

    from image_correction.count_qualification import CountQualificationError
    from image_correction.vlm_provider_ids import PROVIDER_LOCAL

    if route in {"claude", "gemini", "openai"}:
        return ()
    if route not in {"vlm", "sam"}:
        raise CountQualificationError("the run command does not implement this count route")
    groups: list[str] = []
    if route == "sam":
        segmentation = resolved.settings.segmentation
        if segmentation is None:
            raise CountQualificationError("sam needs the configured segmentation service")
        if segmentation.deployment_mode == "managed_local":
            groups.append("sam3")
        if _cloud_concept_provider(resolved) is not None:
            return tuple(groups)
    elif resolved.settings.verification.provider_id != PROVIDER_LOCAL:
        raise CountQualificationError("vlm needs the configured local verification provider")
    vision = resolved.settings.require_vision()
    if vision.deployment_mode == "managed_local":
        # Protocol group of the implemented managed GGUF artifact verifier. Attached/external
        # servers own their weights; selecting one must not trigger a local Qwen artifact check.
        if vision.required_weight_format != "gguf" or vision.runtime != "llama_cpp":
            raise CountQualificationError("no preflight artifact adapter for this managed VLM")
        groups.append("vlm_qwen_gguf")
    return tuple(groups)


def _refused(error: Exception) -> int:
    print(json.dumps({"status": "refused", "error": str(error)}), file=sys.stderr)
    return 2


def command_digest(args: argparse.Namespace) -> int:
    from image_correction.count_qualification import CountQualificationError, load_set, set_digest
    from image_correction.paths import ProjectPaths

    try:
        if args.command == "generation-digest":
            from image_correction.generation_count_reader import registered_set

            pictures = registered_set(ProjectPaths(args.project_root), args.set)
            print(
                json.dumps(
                    {
                        "set_id": pictures.set_id,
                        "set_sha256": pictures.digest(),
                        "cases": len(pictures.cases),
                        "trials": sum(len(case.claims) for case in pictures.cases),
                    }
                )
            )
            return 0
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
) -> tuple[CountVerifier, Callable[[Iterable[VisualVerificationRequest]], None]]:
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

    def preflight(requests: Iterable[VisualVerificationRequest]) -> None:
        capacity = reader.batch_capacity(tuple(requests))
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
) -> tuple[CountVerifier, Callable[[Iterable[VisualVerificationRequest]], None]]:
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

    def preflight(requests: Iterable[VisualVerificationRequest]) -> None:
        batch = tuple(requests)
        missing = reader.unregistered(batch)
        if missing:
            raise CountQualificationError(
                f"{len(missing)} claim(s) are not on the pinned gemini job manifest, "
                f"first: {missing[0]}"
            )
        capacity = reader.batch_capacity(batch)
        if capacity.refusal is not None:
            raise CountQualificationError(
                "the Gemini window cannot run the whole batch before its first call: "
                + json.dumps(capacity.as_record(), sort_keys=True)
            )
        record = {"preflight": capacity.as_record(), "run_id": run_id}
        print(json.dumps(record, sort_keys=True), file=sys.stderr)

    return reader, preflight


def _cloud_concept_provider(resolved: ResolvedRuntimeSettings) -> str | None:
    """``claude`` or ``gemini`` when the sam route's English concept is a cloud call, else None."""

    from image_correction.vlm_provider_ids import PROVIDER_LOCAL

    block = resolved.settings.count_verification
    sam = None if block is None else block.sam
    provider = None if sam is None else sam.concept_provider_id
    return None if provider in {None, PROVIDER_LOCAL} else provider


def _concept_client(
    resolved: ResolvedRuntimeSettings, call_ceiling: int | None = None
) -> Callable[[], AbstractContextManager[Any]]:
    """The English-concept client of the sam route; the context owns it.

    ``local``: the count block's local VLM (``count_verification.local_vlm``, decision 659),
    started for the concept phase and stopped on exit, before SAM takes the GPU (one heavy model
    at a time, design 4a; production jobs use the same context,
    ``count_source_counter.counter_client_context``). ``claude`` or ``gemini``
    (decision 564): the cloud client of ``concept_provider_clients``, which the library binds to
    the set's qualification job; ``call_ceiling`` (``--max-concept-calls``) is required and caps
    every call of the run. No credential is read until a call is made.
    """

    from image_correction.count_source_counter import counter_client_context

    if _cloud_concept_provider(resolved) is None:
        if call_ceiling is not None:
            raise ValueError("--max-concept-calls applies to a cloud concept provider only")
        return counter_client_context(resolved, role="sam_concept")
    if call_ceiling is None:
        raise ValueError("a cloud concept provider needs --max-concept-calls (at least 1)")
    from image_correction.concept_provider_clients import cloud_concept_client_factory

    return cloud_concept_client_factory(resolved, call_ceiling=call_ceiling)


def _verbatim_languages(resolved: ResolvedRuntimeSettings) -> frozenset[str]:
    """The profile's ``count_verification.sam.verbatim_languages`` (the claims sent as written)."""

    from image_correction.count_qualification import CountQualificationError

    block = resolved.settings.count_verification
    if block is None or block.sam is None:
        raise CountQualificationError("the profile has no count_verification.sam block")
    return frozenset(block.sam.verbatim_languages)


def _check_concept_calls(
    resolved: ResolvedRuntimeSettings, count_set: object, ceiling: int | None, *, smoke: bool
) -> int:
    """Refuse a cloud run the ceiling or the profile's per-job cap cannot hold (no call).

    A run reserves one call for its smoke: ``1 + K`` must fit ``--max-concept-calls``; the
    smoke alone needs one. K must also fit ``count_verification.sam.concept_max_calls_per_job``,
    and K = 0 is refused (nothing for the translator to read). This is the static check; the
    library then counts the calls the ledger window already booked for the set's qualification
    jobs (a smoke and an earlier run) against the ceiling and checks the window itself.
    Returns K, the calls the set converts.
    """

    from image_correction.count_qualification import (
        CountQualificationError,
        CountVerifierSet,
        concept_plan,
        require_translator_reading,
    )

    if not isinstance(count_set, CountVerifierSet):
        raise ValueError("the count set is invalid")
    if ceiling is None or type(ceiling) is not int or ceiling < 1:
        raise CountQualificationError("--max-concept-calls (at least 1) is required")
    calls = concept_plan(count_set, verbatim_languages=_verbatim_languages(resolved)).calls
    require_translator_reading(calls)  # a set that converts nothing qualifies no translator
    needed = 1 if smoke else 1 + calls
    if needed > ceiling:
        raise CountQualificationError(
            f"--max-concept-calls {ceiling} cannot hold "
            + ("the smoke call" if smoke else f"the smoke call and the set's {calls} conversions")
        )
    block = resolved.settings.count_verification
    cap = None if block is None or block.sam is None else block.sam.concept_max_calls_per_job
    if not smoke and cap is not None and calls > cap:
        raise CountQualificationError(
            f"the set converts {calls} ENTITY texts but concept_max_calls_per_job is {cap}"
        )
    return calls


def _run_sam(
    resolved: ResolvedRuntimeSettings,
    count_set: object,
    concurrency: int,
    call_ceiling: int | None = None,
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
            concept_client=_concept_client(resolved, call_ceiling),
            # The configured segmentation service, one client per request (SAM on demand).
            sam_executor=_support_preview_executor(resolved),
            concurrency=concurrency,
            owner_run_id=f"count-qual-sam.{secrets.token_hex(6)}",
        )
    )


def _run_concept_smoke(
    resolved: ResolvedRuntimeSettings, count_set: object, call_ceiling: int | None
) -> int:
    """One real conversion of the set's first ENTITY text; prints a record, writes no report.

    Books one ``sam_concept`` call in the provider's window (the smoke before the run, decision
    564). Exit 0 when the translator returned an accepted phrase, 1 when it returned none.
    """

    from image_correction.claude_call_ledger import ClaudeLedgerError
    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.count_qualification import (
        CountQualificationError,
        CountVerifierSet,
        cloud_translator_identity,
        run_concept_smoke,
    )
    from image_correction.vlm_providers import ProviderSetupError

    try:
        if not isinstance(count_set, CountVerifierSet):
            raise ValueError("the count set is invalid")
        smoke = run_concept_smoke(
            resolved.settings,
            count_set,
            concept_client=_concept_client(resolved, call_ceiling),
            owner_run_id=f"count-qual-smoke.{secrets.token_hex(6)}",
        )
        key, record = smoke.key, smoke.record
        translator = cloud_translator_identity(resolved.settings)
    except (
        CountQualificationError,
        ClaudeSetupError,
        ClaudeLedgerError,
        ProviderSetupError,
        ValueError,
    ) as error:
        return _refused(error)
    print(
        json.dumps(
            {
                "status": "smoke_passed" if record.phrase is not None else "smoke_failed",
                "provider_id": translator["provider_id"],
                "model_id": translator["model_id"],
                "entity": key[0],
                "languages": sorted(key[1]),
                "concept_source": record.concept_source,
                "phrase": record.phrase,
                "refusal": record.refusal,
                # Read from the ledger (after minus before); null when it could not be read.
                "calls_booked": smoke.booked,
            }
        )
    )
    return 0 if record.phrase is not None else 1


def command_concept_plan(args: argparse.Namespace) -> int:
    """The cloud calls a set needs and the profile's limits for them; no call, no credential."""

    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.count_qualification import (
        CountQualificationError,
        cloud_translator_identity,
        concept_job_sha256,
        concept_plan,
        load_set,
        require_translator_reading,
        set_digest,
    )
    from image_correction.vlm_selection import identity_digest

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        provider = _cloud_concept_provider(resolved)
        if provider is None:
            raise CountQualificationError("the profile has no cloud sam concept provider")
        count_set = load_set(resolved.project_paths, args.set)
        plan = concept_plan(count_set, verbatim_languages=_verbatim_languages(resolved))
        require_translator_reading(plan.calls)
        block = resolved.settings.count_verification
        assert block is not None and block.sam is not None and block.qualification is not None
        translator = cloud_translator_identity(resolved.settings)
        summary = {
            "provider_id": provider,
            "model_id": translator["model_id"],
            "translator_sha256": identity_digest(translator),
            "set_sha256": set_digest(count_set),
            "profile_set_sha256": block.qualification.set_sha256,
            "distinct_keys": len(plan.distinct),
            "conversions": plan.calls,
            "smoke_calls": 1,
            "min_max_concept_calls": 1 + plan.calls,
            "concept_max_calls_per_job": block.sam.concept_max_calls_per_job,
            "job": {"mode": "edit", "original_sha256": concept_job_sha256(plan.set_sha256)},
            "keys": [
                {"entity": entity, "languages": sorted(languages)}
                for entity, languages in plan.converted
            ],
        }
    except (CountQualificationError, ConfigurationError, ValueError) as error:
        return _refused(error)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def command_concept_job(args: argparse.Namespace) -> int:
    """The pinned-manifest entry of a set's cloud concept qualification job; no call."""

    from image_correction.count_qualification import (
        CONCEPT_JOB_LABEL,
        CountQualificationError,
        concept_job_sha256,
        load_set,
        set_digest,
    )
    from image_correction.paths import ProjectPaths
    from image_correction.sam_count_route import SAM_CONCEPT_REVISION

    try:
        digest = set_digest(load_set(ProjectPaths(args.project_root), args.set))
    except (CountQualificationError, ValueError) as error:
        return _refused(error)
    print(
        json.dumps(
            {
                "job": {"mode": "edit", "original_sha256": concept_job_sha256(digest)},
                "label": CONCEPT_JOB_LABEL,
                "prompt_revision": SAM_CONCEPT_REVISION,
                "set_sha256": digest,
            }
        )
    )
    return 0


def command_run(args: argparse.Namespace) -> int:
    from image_correction.claude_call_ledger import ClaudeLedgerError
    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.count_qualification import (
        REPORT_DIRECTORIES,
        CountQualificationError,
        concept_plan,
        load_set,
        require_translator_reading,
        route_identity,
        run_qualification,
        write_report,
    )
    from image_correction.gpu_preflight import RunBinding, enforce_preflight, runtime_gpu_ids
    from image_correction.visual_composition import qwen_visual_verifier_from_settings
    from image_correction.vlm_backends import count_candidate_verifier_role
    from image_correction.vlm_providers import ProviderSetupError

    if not args.confirm_live:
        return _refused(ValueError("run makes live verifier calls; pass --confirm-live"))
    close: Callable[[], None] | None = None
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        smoke = bool(args.concept_smoke)
        output = None
        output_name = ""
        if smoke:
            if args.output is not None:
                raise CountQualificationError("--concept-smoke writes no report: drop --output")
        else:
            if args.output is None:
                raise CountQualificationError("--output is required")
            output_name = args.output
            output = resolved.project_paths.resolve(
                output_name, approved_directories=REPORT_DIRECTORIES
            )
        if output is not None and output.exists():
            raise CountQualificationError("the output report already exists")
        count_set = load_set(resolved.project_paths, args.set)
        # R-256: the operator names the route; it must be the profile's, never substituted.
        block = resolved.settings.count_verification
        configured = None if block is None else block.route
        if args.route != configured:
            raise CountQualificationError(
                f"--route {args.route} is not the configured count_verification.route {configured}"
            )
        concurrency = args.concurrency
        if type(concurrency) is not int or concurrency < 1:
            raise CountQualificationError("--concurrency (at least 1) is required")
        route_groups = _route_groups(resolved, args.route)
        if args.route == "sam":
            # Cloud or local: a set that converts nothing leaves the translator unread, so no
            # report may bind it (decision 564); refused before any server start or call.
            require_translator_reading(
                concept_plan(count_set, verbatim_languages=_verbatim_languages(resolved)).calls
            )
        cloud_concept = args.route == "sam" and _cloud_concept_provider(resolved) is not None
        if smoke and not cloud_concept:
            raise CountQualificationError("--concept-smoke needs a cloud sam concept provider")
        if cloud_concept:
            # Decision 564: the ceiling and the per-job cap hold the whole set before any call.
            _check_concept_calls(resolved, count_set, args.max_concept_calls, smoke=smoke)
        elif args.max_concept_calls is not None:
            raise CountQualificationError(
                "--max-concept-calls applies to a cloud sam concept provider only"
            )
        if smoke:
            return _run_concept_smoke(resolved, count_set, args.max_concept_calls)
        assert output is not None
        # Step 1 of every GPU run (decision 337(2)): before any server start or paid call.
        # The GPUs are the profile's own managed sections for the route's groups; a cloud
        # concept translator starts no local VLM.
        refused = enforce_preflight(
            args.project_root,
            args.preflight_profile,
            RunBinding(
                "count_verifier_qualification",
                (args.config,),
                (output_name,),
                groups=route_groups,  # type: ignore[arg-type]
                gpu_ids=runtime_gpu_ids(args.project_root, (args.config,), route_groups),
            ),
        )
        if refused is not None:
            return refused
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
        elif args.route == "openai":
            from image_correction.openai_count_route import OpenAICountVerifier

            if block is None or block.use != "qualify_only":
                raise CountQualificationError("OpenAI count qualification needs use qualify_only")
            openai = OpenAICountVerifier(resolved)
            verifier, preflight = openai, openai.preflight_qualification
        elif args.route == "vlm":
            role = count_candidate_verifier_role(resolved.settings)
            if role == "generation_verifier":
                verifier, transport = qwen_visual_verifier_from_settings(
                    resolved, verifier_role=role
                )
            else:
                verifier, transport = qwen_visual_verifier_from_settings(resolved)
            close = transport.close
        elif args.route != "sam":
            raise CountQualificationError("the run command does not implement this count route")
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
            report = _run_sam(resolved, count_set, concurrency, args.max_concept_calls)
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
    from image_correction.paths import ProjectPathError, ProjectPaths

    try:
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


def command_generation(args: argparse.Namespace) -> int:
    """Use the named generation verifier and the shared reservation ledger."""
    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.count_qualification import (
        REPORT_DIRECTORIES,
        CountQualificationError,
        write_report,
    )
    from image_correction.generation_count_reader import registered_set, run_generation
    from image_correction.paths import ProjectPathError

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        paths = resolved.project_paths
        pictures = registered_set(paths, args.set)
        output = paths.resolve(args.output, approved_directories=REPORT_DIRECTORIES)
        if output.exists() or output.is_symlink():
            raise ValueError("a generation qualification needs a new report file")
        result = asyncio.run(
            run_generation(
                resolved, pictures, concurrency=args.concurrency, confirm_live=args.confirm_live
            )
        )
        digest = write_report(result, output)
        print(json.dumps({"report_sha256": digest, **result.summary.model_dump()}))
        return 0 if result.summary.passed else 1
    except (ValueError, CountQualificationError, ConfigurationError, ProjectPathError) as error:
        return _refused(error)
    except Exception:
        return _refused(ValueError("generation qualification aborted, inspect ledger before rerun"))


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
    digest = commands.add_parser("digest", parents=[shared])
    generation_digest = commands.add_parser("generation-digest", parents=[shared])
    generation_digest.add_argument("--set", required=True)
    generation_digest.set_defaults(handler=command_digest)

    generation = commands.add_parser(
        "generation",
        parents=[shared],
        help="measure scoped candidate counts on registered pictures",
    )
    generation.add_argument("--config", required=True)
    generation.add_argument("--set", required=True)
    generation.add_argument("--output", required=True)
    generation.add_argument("--concurrency", required=True, type=int)
    generation.add_argument("--confirm-live", action="store_true")
    generation.set_defaults(handler=command_generation)
    digest.add_argument("--set", required=True, help="project-relative set file")
    digest.set_defaults(handler=command_digest)
    run = commands.add_parser("run", parents=[shared], help="qualify the configured verifier route")
    run.add_argument("--config", required=True, help="project-relative profile under configs/")
    run.add_argument(
        "--route",
        required=True,
        choices=REPORT_ROUTE_KINDS,
        help="the count_verification.route (run qualifies vlm, claude, gemini, openai, sam)",
    )
    run.add_argument("--set", required=True, help="project-relative registered set file")
    run.add_argument(
        "--output", default=None, help="new report file under runs/ (not with --concept-smoke)"
    )
    run.add_argument(
        "--concurrency",
        type=int,
        required=True,
        help="calls in flight (at least 1); explicit for every route",
    )
    run.add_argument(
        "--max-concept-calls",
        type=int,
        default=None,
        help=(
            "route sam with a cloud concept provider: the ceiling on its provider calls; a run "
            "needs 1 + the set's conversions (see concept-plan), the smoke needs 1"
        ),
    )
    run.add_argument(
        "--concept-smoke",
        action="store_true",
        help="route sam, cloud concept: convert the first ENTITY text once; no report, no SAM",
    )
    run.add_argument("--confirm-live", action="store_true")
    add_preflight_argument(run)
    run.set_defaults(handler=command_run)
    plan = commands.add_parser(
        "concept-plan",
        parents=[shared],
        help="the cloud calls a set needs and the profile's limits for them (no call)",
    )
    plan.add_argument("--config", required=True, help="project-relative profile under configs/")
    plan.add_argument("--set", required=True, help="project-relative set file")
    plan.set_defaults(handler=command_concept_plan)
    job = commands.add_parser(
        "concept-job",
        parents=[shared],
        help="the pinned-manifest entry of a set's cloud concept qualification job (no call)",
    )
    job.add_argument("--set", required=True, help="project-relative set file")
    job.set_defaults(handler=command_concept_job)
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
