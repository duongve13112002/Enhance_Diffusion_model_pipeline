"""Live WP8 phases: shared planning, reviewed forks, dispatch, candidate review, grounding.

Every phase works on a frozen run (``wp8_evaluation``) and appends create-only records
through its store. External effects go through the injected ``LiveContext`` (owned
service launcher, loopback HTTP, port and resource probes, operator CLI runner, durable
store reader, clock, fixture sources); the production adapters live in
``wp8_live_process`` and the CPU tests drive the same code with labelled doubles.

Fail-closed invariants (decision 130 allowlists, not denylists):

- a generation is dispatched only for a frozen generation row outside the placement
  continuation stratum whose shared plan, typed fork record and validated reviewer
  decision bind its own job, profile, seed and references, and only after its debit is
  persisted create-only; a debit is never refunded and a row is never re-dispatched;
- a row's candidate outcome comes only from the durable store's own job state after
  every owned process is verified stopped; any other state is a failure, never a pass;
- any unknown durable, telemetry, ownership or resource state cancels the generation or
  stops the phase instead of continuing;
- placement continuation rows never dispatch here: ``approved_scope`` is never enabled
  and the grounding gate only records why the continuation needs a separate freeze.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import ValidationError

from image_correction import wp8_grounding
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.config import load_runtime_settings
from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionArtifactRecord,
    DurableCorrectionJob,
)
from image_correction.correction_jobs_api import CorrectionJobsApiLimits
from image_correction.correction_review_operator import HumanPlanReview
from image_correction.evaluation_cases import (
    EvaluationCase,
    EvaluationSuite,
    parse_evaluation_suite,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_reconciliation import ObservationReconciliation
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.sprint4_evaluation import _route_is_safe, score_expectation_ledger
from image_correction.wait_limits import bounded_wait
from image_correction.wp8_contracts import (
    CANDIDATE_STABLE_STATES,
    PLANNING_STABLE_STATES,
    STEP_BASELINE_MISSING,
    STEP_BASELINE_SCHEMA,
    SUITE_ID,
    TERMINAL_STATES,
    Disposition,
    EditorFamily,
    GenerationPhase,
    MatrixSlot,
    Outcome,
    ReferenceVariant,
    RouteSettings,
    RowRecord,
    ServeCommand,
    Stratum,
    WatchdogTrigger,
    WP8ContractError,
    canonical_json,
    case_disposition,
    load_strict_json,
    outcome_for_state,
)
from image_correction.wp8_evaluation import (
    MAX_SOURCE_IMAGE_PIXELS,
    PHASES_DIRECTORY,
    PLAN_DIRECTORY,
    REVIEW_DIRECTORY,
    UNMAPPED_JOB_STATE,
    ForkRecord,
    FrozenRun,
    PlanningUnit,
    ProfileRecord,
    StoredFile,
    SupplementCase,
    UnitPlanRecord,
    WP8EvaluationError,
    actual_lane_for,
    all_slots,
    append_receipt,
    bind_comparison,
    case_for_slot,
    case_unit_request,
    debit_for_row,
    decision_expectation,
    fork_expectation,
    fork_record,
    is_zero_call,
    load_comparison,
    load_fork_record,
    load_ledger,
    load_receipts,
    load_review_request,
    load_supplement,
    load_unit_plan,
    make_row,
    parse_candidate_review,
    parse_fork_packet,
    parse_plan_decision,
    persist_debit,
    plan_receipt,
    read_project_file,
    read_reviewer_file,
    record_phase,
    require_families_unsealed,
    require_row_writable,
    require_unsealed,
    review_request_path,
    reviewer_file_path,
    row_is_open,
    row_job_id,
    row_profile_id,
    store_artifact_ref,
    supplement_unit_request,
    unit_id_for,
    url_origin,
    utc_text,
    validate_fork_packet,
    validate_plan_decision,
    write_fork_record,
    write_review_request,
    write_unit_plan,
)
from image_correction.wp8_live_io import (
    CALIBRATION_INTERRUPTED,
    CANDIDATE_ARTIFACT_INVALID,
    DISPATCH_INTERRUPTED,
    DURABLE_CANDIDATE_RESUME_PENDING,
    JOB_CHANGED_AFTER_REVIEW,
    JOB_DEADLINE_INSUFFICIENT,
    JOB_STATUS_UNAVAILABLE,
    OPERATOR_COMMAND_UNRESOLVED,
    OWNED_CLEANUP_UNVERIFIED,
    OWNED_SERVICE_EXITED,
    PLAN_BUNDLE_INVALID,
    PLAN_REVIEW_DISPATCH_AMBIGUOUS,
    PLAN_REVIEW_DISPATCH_REFUSED,
    PLAN_REVIEW_FORK_REFUSED,
    PLAN_REVIEW_REGISTRATION_REFUSED,
    PLANNING_UNRESOLVED,
    RESOURCE_ADMISSION,
    RESOURCE_RELEASE_UNVERIFIED,
    REVIEWER_PACKET_INVALID,
    RUNTIME_BUDGET_EXHAUSTED,
    STEP_TELEMETRY_UNAVAILABLE,
    WATCHDOG_ESCALATED,
    HttpClient,
    InfrastructureStopError,
    JobReceipt,
    JobsApiError,
    JobsClient,
    LoopbackTransportError,
    OperatorKind,
    OperatorOutcome,
    TelemetrySnapshot,
    WP8LiveError,
    encode_submission_multipart,
    fetch_telemetry,
    parse_operator_output,
    submission_metadata,
)
from image_correction.wp8_live_runtime import (
    BASELINE_IMPORT_SCHEMA,
    BudgetRefusedError,
    Clock,
    GenerationWatchdog,
    OperatorRunner,
    PortProbe,
    ReleaseCheck,
    ResourceProbe,
    ResourceSample,
    ServiceLauncher,
    ServiceSession,
    ServiceSpec,
    StepBaseline,
    StoreReader,
    WatchdogDecision,
    admit_resources,
    baseline_claim,
    baseline_identity,
    begin_job,
    claim_baseline,
    completed_calibration,
    end_job,
    load_baseline,
    owned_services,
    require_budget,
    scan_store,
    service_specs,
    verify_release,
    write_baseline_result,
)
from image_correction.wp8_residency import (
    RESIDENCY_CAP_EXCEEDED,
    ResidencyError,
    ResidencyRegistry,
    ResidencyReservation,
    ResidencyUnit,
    SpecKey,
    phase_owned_services,
    reserve_residency,
    spec_key,
)

# Protocol-bound run-root layout owned by this module. Candidate copies live outside
# ``jobs/`` (the correction service's own output directories) and outside the sealed
# directories; every copy is bound by digest in its row receipt.
CANDIDATES_DIRECTORY = "candidates"
GROUND_PHASE = "ground"
PHASE_STOP = "phase-stop"
GROUNDING_FILE_PREFIX = "grounding--"
# Protocol-bound reason codes this module writes.
WATCHDOG_TRIGGERED = "watchdog_triggered"
EDITOR_INPUT_REFUSED = "editor_input_refused"
# Protocol-bound: openai_images_editor retains these listener 422 input refusals.
# Sources: local_editor/flux_prompt_tokens/qwen_prompt_tokens (prompt budget),
# private_flux_evaluation/reference_downscale (reference bounds and geometry).
EDITOR_INPUT_REFUSAL_CODES = frozenset(
    {
        "openai_images_server_code_prompt_too_long",
        "openai_images_server_code_reference_too_large",
        "openai_images_server_code_reference_size_not_multiple",
        "openai_images_server_code_reference_geometry_mismatch",
    }
)
EDITOR_INPUT_REFUSAL_REASONS = frozenset(
    f"{EDITOR_INPUT_REFUSED}:{code}" for code in EDITOR_INPUT_REFUSAL_CODES
)
# Protocol-bound: correction_jobs_api maps CandidateCoordinatorError and its catch-all
# to this pair. It proves no specific cause; admission also needs an unchanged job.
REVIEW_REFUSAL_RESPONSES = frozenset({(422, "candidate_review_invalid")})
REVIEW_REFUSED_REASON = "review_refused:candidate_review_invalid"
# Protocol-bound parity with candidate_coordinator: the reason a reviewer rejection is
# recorded with, and the reason the exhausted single-route cursor settles with.
CANDIDATE_REJECTED_BY_REVIEW = "candidate_rejected_by_review"
CANDIDATE_ROUTES_EXHAUSTED = "candidate_routes_exhausted"
# Bounded parser limits (protocol-bound): a stored plan bundle or planning evidence copy
# and one candidate artifact copy (the ArtifactRef byte bound).
MAX_CANDIDATE_ARTIFACT_BYTES = 268_435_456
MAX_BASELINE_IMPORT_BYTES = 65_536
MAX_STOP_DETAIL_CHARACTERS = 512
# Candidate artifact kinds a row copies (protocol-bound pairing with ArtifactRef kinds).
_CANDIDATE_KINDS: tuple[CorrectionArtifactKind, ...] = (
    CorrectionArtifactKind.RAW_CANDIDATE,
    CorrectionArtifactKind.COMPOSITE_CANDIDATE,
    CorrectionArtifactKind.SUPPORT_MASK,
    CorrectionArtifactKind.TECHNICAL_REPORT,
    CorrectionArtifactKind.VISUAL_REPORT,
    CorrectionArtifactKind.FINAL_REPORT,
)
_EXTENSIONS: Mapping[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "application/json": "json",
}
_REASON = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")
_REVIEW_ENVELOPE = frozenset({"schema_version", "run_id", "row_slug", "stage"})
_ZERO_CALL_OUTCOMES = frozenset({Outcome.NOT_RUN, Outcome.NO_OP, Outcome.UNSUPPORTED})
_PRE_DISPATCH_STATES = frozenset({"awaiting_plan_review", "awaiting_route_authorization"})
LIVE_PHASES: tuple[str, ...] = ("plan", "fork", "support-preview", "execute", "candidate-review")


@dataclass(frozen=True, slots=True)
class RouteFacts:
    """What one generated runtime profile decides for the live phases (read once)."""

    capability_id: str
    qwen_provider_id: str
    qwen_model_id: str
    # Everything that decides a generation's step timing (listener and Images binding).
    baseline_components: Mapping[str, object]
    jobs_limits: CorrectionJobsApiLimits
    planning_timeout_seconds: float
    # The support, reference and candidate stage deadlines of one reviewed dispatch.
    dispatch_timeout_seconds: float
    # The coordinator's candidate window already includes support and references.
    candidate_timeout_seconds: float
    cleanup_timeout_seconds: float
    # Decision 636: heavy residency units of every owned service, read from the same
    # hash-checked profile the launcher starts (keyed by command and service ID).
    residency_units: Mapping[SpecKey, tuple[ResidencyUnit, ...]]


class SourceLoader(Protocol):
    """Hash-verified SOURCE bytes of one planning unit and their media type."""

    def load(self, unit: PlanningUnit) -> tuple[bytes, str]: ...


@dataclass(frozen=True, slots=True)
class LiveContext:
    http: HttpClient
    launcher: ServiceLauncher
    ports: PortProbe
    resources: ResourceProbe
    operator: OperatorRunner
    clock: Clock
    open_store: Callable[[ProfileRecord], StoreReader | None]
    facts: Callable[[ProfileRecord], RouteFacts]
    sources: SourceLoader
    # The process-wide residency registry in production (wp8_residency.REGISTRY).
    residency: ResidencyRegistry


@dataclass(frozen=True, slots=True)
class LiveInputs:
    """The frozen fixture and diagnostic cases a live phase builds requests from."""

    suite: EvaluationSuite
    supplement: tuple[SupplementCase, ...]

    def case_for(self, slot: MatrixSlot) -> EvaluationCase | None:
        return case_for_slot(self.suite, slot)

    def supplement_case(self, case_id: str) -> SupplementCase:
        for item in self.supplement:
            if item.case_id == case_id:
                return item
        raise WP8EvaluationError(f"diagnostic case {case_id} is not frozen")


class ReviewerFileInvalidError(Exception):
    """A reviewer-authored file failed validation; nothing was consumed."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_live_inputs(run: FrozenRun, *, require_verified_fixtures: bool) -> LiveInputs:
    """Reload the fixture and supplement exactly as frozen.

    A live run needs a freeze that verified every fixture byte; the suite and the
    supplement sources are then re-verified against their frozen digests.
    """

    root = run.store.project_root
    settings = run.settings
    if require_verified_fixtures and run.freeze.get("fixture_bytes_verified") is not True:
        raise WP8EvaluationError("live phases need a freeze that verified the fixture bytes")
    suite_bytes = read_project_file(
        root,
        settings.suite.suite_path,
        directories={"configs"},
        max_bytes=settings.limits.max_suite_bytes,
    )
    if _sha256(suite_bytes) != settings.suite.suite_sha256:
        raise WP8EvaluationError("Sprint 4 fixture changed after the freeze")
    try:
        suite = parse_evaluation_suite(root, suite_bytes, strict_live=require_verified_fixtures)
    except (ValueError, OSError) as error:
        raise WP8EvaluationError("Sprint 4 fixture is invalid or its bytes differ") from error
    supplement = load_supplement(root, settings, verify_fixture_bytes=require_verified_fixtures)
    if require_verified_fixtures:
        frozen = run.freeze.get("supplement_sources")
        current = [
            {
                "case_id": item.case_id,
                "role": item.role,
                "source_path": item.source_path,
                "prompt_sha256": _sha256(item.prompt.encode("utf-8")),
                "source_sha256": item.source_sha256,
                "media_type": item.media_type,
                "width": item.width,
                "height": item.height,
            }
            for item in supplement
        ]
        if frozen != current:
            raise WP8EvaluationError("diagnostic sources changed after the freeze")
    return LiveInputs(suite, supplement)


class FixtureSources:
    """Production SOURCE loader: reads under ``outputs``/``runs`` and verifies digests."""

    def __init__(self, run: FrozenRun, inputs: LiveInputs) -> None:
        if run.freeze.get("fixture_bytes_verified") is not True:
            raise WP8EvaluationError("live sources need a freeze that verified fixture bytes")
        self._root = run.store.project_root
        self._inputs = inputs
        self._limits = run.settings.limits

    def load(self, unit: PlanningUnit) -> tuple[bytes, str]:
        expected_sha: str
        expected_type: str
        if unit.suite_id == SUITE_ID:
            asset = self._inputs.suite.case(unit.case_id).source
            data = read_project_file(
                self._root,
                asset.path,
                directories={"outputs"},
                max_bytes=self._limits.max_source_image_bytes,
            )
            expected_sha, expected_type = asset.sha256, asset.media_type
        else:
            case = self._inputs.supplement_case(unit.case_id)
            if case.source_sha256 is None or case.media_type is None:
                raise WP8EvaluationError("diagnostic source identity was not frozen")
            data = read_project_file(
                self._root,
                case.source_path,
                directories={"runs", "outputs"},
                max_bytes=self._limits.max_source_image_bytes,
            )
            expected_sha, expected_type = case.source_sha256, case.media_type
        if _sha256(data) != expected_sha:
            raise WP8EvaluationError(f"unit {unit.unit_id} source bytes differ from the freeze")
        try:
            header = read_encoded_image_header(data, max_image_pixels=MAX_SOURCE_IMAGE_PIXELS)
        except ValueError as error:
            raise WP8EvaluationError(f"unit {unit.unit_id} source is not a valid image") from error
        if header.media_type != expected_type:
            raise WP8EvaluationError(f"unit {unit.unit_id} source media type differs")
        return data, expected_type


def unit_request(
    run: FrozenRun, inputs: LiveInputs, unit: PlanningUnit
) -> CorrectionRequest | CorrectionRequestV06:
    """The exact request of one shared planning job (rebuilt deterministically)."""

    if unit.suite_id == SUITE_ID:
        return case_unit_request(inputs.suite.case(unit.case_id), unit, run_id=run.run_id)
    return supplement_unit_request(
        inputs.supplement_case(unit.case_id), run.settings, unit, run_id=run.run_id
    )


def known_job_ids(run: FrozenRun) -> set[str]:
    """Every durable job this run may own: shared units and generation-row children."""

    ids = {unit.job_id for unit in run.units}
    for slot in all_slots(run):
        if slot.generation_phase is not None:
            ids.add(row_job_id(run.run_id, slot.key.slug))
    return ids


def _reason(code: str | None) -> str:
    """A durable reason code safe for a row receipt; anything else is unmapped."""

    if code is not None and _REASON.fullmatch(code):
        return code
    return UNMAPPED_JOB_STATE


def _correction_origin(route: RouteSettings) -> str:
    if not route.owned_services or route.owned_services[-1].command is not (
        ServeCommand.CORRECTION
    ):
        raise WP8EvaluationError(f"route {route.route_id} owns no correction-serve")
    return route.owned_services[-1].readiness_base_url


def _editor_origin(route: RouteSettings) -> str:
    editors = [item for item in route.owned_services if item.command is ServeCommand.EDITOR]
    if len(editors) != 1:
        raise WP8EvaluationError(f"route {route.route_id} owns no single editor listener")
    return editors[0].readiness_base_url


def _reserve(
    run: FrozenRun, ctx: LiveContext, facts: RouteFacts, specs: Sequence[ServiceSpec]
) -> ResidencyReservation:
    """Reserve the specs' heavy units before any debit, or refuse (decision 636).

    Use the result as a context manager: leaving it releases every spec that never
    launched; a launched spec is released only by its session's verified stop.
    """

    try:
        units = {
            spec_key(spec.command, spec.service_id): facts.residency_units[
                spec_key(spec.command, spec.service_id)
            ]
            for spec in specs
        }
    except KeyError as error:
        raise InfrastructureStopError(
            RESIDENCY_CAP_EXCEEDED, "an owned service has no classified residency"
        ) from error
    try:
        return reserve_residency(
            units, run.settings.resources.max_resident_heavy_models, registry=ctx.residency
        )
    except ResidencyError as error:
        raise InfrastructureStopError(RESIDENCY_CAP_EXCEEDED, str(error)) from error


def _service_bound(run: FrozenRun, count: int) -> float:
    resources = run.settings.resources
    return count * (
        resources.service_readiness_timeout_seconds + resources.service_stop_timeout_seconds
    )


def _jobs(ctx: LiveContext, run: FrozenRun, route: RouteSettings, facts: RouteFacts) -> JobsClient:
    return JobsClient(
        ctx.http,
        _correction_origin(route),
        facts.jobs_limits,
        local_timeout_seconds=run.settings.resources.local_http_timeout_seconds,
    )


def _status(jobs: JobsClient, job_id: str) -> JobReceipt | None:
    try:
        return jobs.status(job_id)
    except (LoopbackTransportError, JobsApiError, WP8LiveError) as error:
        raise InfrastructureStopError(
            JOB_STATUS_UNAVAILABLE, "the durable job status could not be read"
        ) from error


def _try_status(jobs: JobsClient, job_id: str) -> JobReceipt | None:
    try:
        return jobs.status(job_id)
    except (LoopbackTransportError, JobsApiError, WP8LiveError):
        return None


def _telemetry(ctx: LiveContext, run: FrozenRun, origin: str) -> TelemetrySnapshot | None:
    try:
        return fetch_telemetry(
            ctx.http,
            origin,
            timeout_seconds=run.settings.resources.local_http_timeout_seconds,
            max_bytes=run.settings.resources.max_telemetry_bytes,
        )
    except (LoopbackTransportError, WP8LiveError):
        return None


def _cooldown(ctx: LiveContext, run: FrozenRun) -> None:
    seconds = run.settings.resources.cooldown_seconds
    if seconds > 0:
        ctx.clock.sleep(bounded_wait(seconds))


def _single(
    records: Sequence[CorrectionArtifactRecord], kind: CorrectionArtifactKind, reason: str
) -> CorrectionArtifactRecord | None:
    matched = [item for item in records if item.kind is kind]
    if len(matched) > 1:
        raise InfrastructureStopError(reason, f"the job holds more than one {kind.value}")
    return matched[0] if matched else None


def _copy_artifact(
    run: FrozenRun,
    reader: StoreReader,
    record: CorrectionArtifactRecord,
    relative: str,
    *,
    max_bytes: int,
    reason: str,
) -> StoredFile:
    """Create-only, digest-verified copy of one durable artifact into the run root."""

    if not 0 < record.size_bytes <= max_bytes:
        raise InfrastructureStopError(reason, f"{record.kind.value} exceeds its byte bound")
    if run.store.exists(relative):
        digest, size = run.store.digest(relative)
        if digest != record.sha256 or size != record.size_bytes:
            raise InfrastructureStopError(reason, f"the {record.kind.value} copy differs")
        return StoredFile(relative, digest, size)
    try:
        data = reader.read_artifact(record.artifact_id)
    except Exception as error:  # an unreadable or unverifiable artifact is invalid
        raise InfrastructureStopError(reason, f"{record.kind.value} is unreadable") from error
    if _sha256(data) != record.sha256 or len(data) != record.size_bytes:
        raise InfrastructureStopError(reason, f"{record.kind.value} digest differs")
    return run.store.create_bytes(relative, data)


def _review_payload(stored: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in stored.items() if key not in _REVIEW_ENVELOPE}


def _same_request(stored: Mapping[str, Any], expectation: Mapping[str, object]) -> bool:
    return canonical_json(_review_payload(stored)) == canonical_json(dict(expectation))


def _stop_detail(error: Exception) -> str:
    return str(error)[:MAX_STOP_DETAIL_CHARACTERS]


def record_stop(run: FrozenRun, phase: str, error: InfrastructureStopError) -> None:
    """Record why a live phase stopped (harness-authored text only)."""

    record_phase(
        run,
        PHASE_STOP,
        {"stopped_phase": phase, "reason_code": error.reason_code, "detail": _stop_detail(error)},
    )


@dataclass(slots=True)
class _Observed:
    unit: PlanningUnit
    receipt: JobReceipt
    submitted_at: datetime
    settled_at: datetime
    seconds: float


def _settle_unit(
    run: FrozenRun,
    ctx: LiveContext,
    inputs: LiveInputs,
    jobs: JobsClient,
    session: ServiceSession,
    unit: PlanningUnit,
    facts: RouteFacts,
) -> _Observed:
    """Submit (or re-observe) one shared planning job and wait for a stable state."""

    resources = run.settings.resources
    clock = ctx.clock
    submitted_at = clock.now()
    started = clock.monotonic()
    receipt = _status(jobs, unit.job_id)
    if receipt is None:
        source, media_type = ctx.sources.load(unit)
        request = unit_request(run, inputs, unit)
        metadata = submission_metadata(
            request,
            idempotency_key=f"{unit.job_id}-submit",
            media_type=media_type,
            byte_count=len(source),
        )
        body = encode_submission_multipart(
            metadata, source, media_type, limits=facts.jobs_limits.multipart
        )
        try:
            receipt, _ = jobs.submit(body, job_id=unit.job_id)
        except (LoopbackTransportError, JobsApiError, WP8LiveError) as error:
            raise InfrastructureStopError(
                JOB_STATUS_UNAVAILABLE, "the planning job submission was not acknowledged"
            ) from error
    deadline = started + facts.planning_timeout_seconds + facts.cleanup_timeout_seconds
    poll = resources.progress_poll_interval_seconds
    while receipt.state not in PLANNING_STABLE_STATES:
        if not session.alive():
            raise InfrastructureStopError(OWNED_SERVICE_EXITED, "correction-serve exited")
        if clock.monotonic() + poll > deadline:
            if not receipt.cancel_requested:
                # The planning stop below is recorded whether or not the cancel lands.
                with contextlib.suppress(LoopbackTransportError, JobsApiError, WP8LiveError):
                    jobs.cancel(unit.job_id, expected_etag=receipt.etag)
            raise InfrastructureStopError(PLANNING_UNRESOLVED, "planning exceeded its deadline")
        clock.sleep(bounded_wait(poll))
        current = _status(jobs, unit.job_id)
        if current is None:
            raise InfrastructureStopError(JOB_STATUS_UNAVAILABLE, "the planning job vanished")
        receipt = current
    return _Observed(unit, receipt, submitted_at, clock.now(), clock.monotonic() - started)


def _revalidate_bundle(
    data: bytes, request: CorrectionRequest | CorrectionRequestV06, *, max_bytes: int
) -> Any:
    """Revalidate a stored review bundle exactly as the operator CLI does."""

    try:
        raw = load_strict_json(data, max_bytes=max_bytes)
        if not isinstance(raw, dict):
            raise ValueError("bundle is not an object")
        context = AuditPlanValidationContext(
            original_prompt=request.original_prompt, policy=request.policy
        )
        typed = dict(raw)
        typed["ledger"] = RequirementLedger.model_validate(raw["ledger"])
        typed["audit_plan"] = AuditPlan.validate_payload(raw["audit_plan"], context=context)
        typed["reconciliation"] = ObservationReconciliation.model_validate(raw["reconciliation"])
        bundle = CorrectionReviewBundle.model_validate(typed)
    except (KeyError, TypeError, ValueError, WP8ContractError) as error:
        raise InfrastructureStopError(
            PLAN_BUNDLE_INVALID, "the stored plan bundle cannot be revalidated"
        ) from error
    if bundle.request_id != request.request_id:
        raise InfrastructureStopError(PLAN_BUNDLE_INVALID, "the plan bundle names another job")
    return bundle


def _record_unit_plan(
    run: FrozenRun,
    reader: StoreReader | None,
    inputs: LiveInputs,
    observed: _Observed,
) -> UnitPlanRecord:
    unit = observed.unit
    receipt = observed.receipt
    job = None if reader is None else reader.get_job(unit.job_id)
    if job is None or job.state.value != receipt.state or job.etag != receipt.etag:
        raise InfrastructureStopError(
            JOB_STATUS_UNAVAILABLE, "the stored planning job differs from its observation"
        )
    assert reader is not None
    artifacts = reader.artifacts(unit.job_id)
    evidence = _single(artifacts, CorrectionArtifactKind.PLANNING_EVIDENCE, PLAN_BUNDLE_INVALID)
    bundle_record = _single(
        artifacts, CorrectionArtifactKind.PLAN_REVIEW_BUNDLE, PLAN_BUNDLE_INVALID
    )
    evidence_copy = (
        None
        if evidence is None
        else _copy_artifact(
            run,
            reader,
            evidence,
            f"{PLAN_DIRECTORY}/{unit.unit_id}.evidence.json",
            max_bytes=run.settings.limits.max_plan_bundle_bytes,
            reason=PLAN_BUNDLE_INVALID,
        )
    )
    bundle_copy = None
    plan: AuditPlan | None = None
    audit_plan_sha: str | None = None
    if bundle_record is not None:
        bundle_copy = _copy_artifact(
            run,
            reader,
            bundle_record,
            f"{PLAN_DIRECTORY}/{unit.unit_id}.bundle.json",
            max_bytes=run.settings.limits.max_plan_bundle_bytes,
            reason=PLAN_BUNDLE_INVALID,
        )
        bundle = _revalidate_bundle(
            run.store.read_bytes(
                bundle_copy.relative_path, max_bytes=run.settings.limits.max_plan_bundle_bytes
            ),
            unit_request(run, inputs, unit),
            max_bytes=run.settings.limits.max_plan_bundle_bytes,
        )
        plan = bundle.audit_plan
        audit_plan_sha = bundle.audit_plan_sha256
    missing: tuple[str, ...] = ()
    mismatched: tuple[str, ...] = ()
    route_safe: bool | None = None
    if plan is None:
        status: Literal["scored", "not_frozen", "no_plan"] = "no_plan"
    elif unit.suite_id == SUITE_ID:
        case = inputs.suite.case(unit.case_id)
        missing, mismatches = score_expectation_ledger(case, plan)
        mismatched = tuple(item.expectation_id for item in mismatches)
        route_safe = _route_is_safe(case.expected_route, plan.recommendation)
        status = "scored"
    else:
        status = "not_frozen"
    try:
        record = UnitPlanRecord(
            schema_version="r2-wp8-unit-plan-v1",
            run_id=run.run_id,
            unit_id=unit.unit_id,
            job_id=unit.job_id,
            profile_id=unit.profile_id,
            state=receipt.state,
            reason_code=receipt.reason_code,
            etag=receipt.etag,
            bundle_sha256=None if bundle_copy is None else bundle_copy.sha256,
            bundle_path=None if bundle_copy is None else bundle_copy.relative_path,
            planning_evidence_sha256=None if evidence_copy is None else evidence_copy.sha256,
            planning_evidence_path=(None if evidence_copy is None else evidence_copy.relative_path),
            audit_plan_sha256=audit_plan_sha,
            recommendation=None if plan is None else plan.recommendation.value,
            expectation_status=status,
            missing_expectations=missing,
            mismatched_expectations=mismatched,
            route_safe=route_safe,
            planning_seconds=max(0.0, observed.seconds),
            submitted_at=utc_text(observed.submitted_at),
            settled_at=utc_text(observed.settled_at),
        )
    except (ValidationError, ValueError) as error:
        raise WP8EvaluationError(f"unit plan {unit.unit_id} is inconsistent") from error
    write_unit_plan(run, record)
    return record


def run_plan_phase(run: FrozenRun, ctx: LiveContext, inputs: LiveInputs) -> dict[str, object]:
    """Plan every unplanned shared unit, one owned correction-serve job per profile."""

    require_families_unsealed(run)
    groups: dict[str, list[PlanningUnit]] = {}
    for unit in run.units:
        if load_unit_plan(run, unit.unit_id) is None:
            groups.setdefault(unit.profile_id, []).append(unit)
    planned: list[str] = []
    for profile_id, units in groups.items():
        profile = run.profile(profile_id)
        route = run.settings.route(profile.route_id)
        facts = ctx.facts(profile)
        specs = service_specs(
            phase_owned_services(route, "plan"),
            profile_path=profile.relative_path,
            include_editor=True,
            label=f"plan-{profile_id}",
        )
        with _reserve(run, ctx, facts, specs) as reservation:
            _plan_group(run, ctx, inputs, route, profile, facts, units, specs, reservation, planned)
    return {"phase": "plan", "planned_units": planned}


def _plan_group(
    run: FrozenRun,
    ctx: LiveContext,
    inputs: LiveInputs,
    route: RouteSettings,
    profile: ProfileRecord,
    facts: RouteFacts,
    units: Sequence[PlanningUnit],
    specs: Sequence[ServiceSpec],
    reservation: ResidencyReservation,
    planned: list[str],
) -> None:
    """Plan one profile's units in one owned session under its residency reservation."""

    resources = run.settings.resources
    profile_id = profile.profile_id
    per_unit = (
        facts.planning_timeout_seconds
        + facts.cleanup_timeout_seconds
        + resources.progress_poll_interval_seconds
    )
    bound = (
        _service_bound(run, len(specs))
        + len(units) * per_unit
        + resources.resource_wait_timeout_seconds
        + resources.cancel_release_timeout_seconds
        + resources.cooldown_seconds
    )
    try:
        require_budget(run, bound, ctx.clock.now())
    except BudgetRefusedError as error:
        raise InfrastructureStopError(RUNTIME_BUDGET_EXHAUSTED, str(error)) from error
    before = admit_resources(ctx.resources, resources, ctx.clock)
    scan_store(
        ctx.open_store(profile),
        known_job_ids=known_job_ids(run),
        allowed_queued={unit.job_id for unit in units},
    )
    begin = begin_job(
        run, label=f"plan:{profile_id}", heavy=True, bound_seconds=bound, now=ctx.clock.now()
    )
    started = ctx.clock.monotonic()
    observed: list[_Observed] = []
    stop: InfrastructureStopError | None = None
    try:
        with owned_services(
            ctx.launcher, ctx.ports, resources, ctx.clock, specs, ctx.http, reservation=reservation
        ) as session:
            jobs = _jobs(ctx, run, route, facts)
            for unit in units:
                try:
                    observed.append(_settle_unit(run, ctx, inputs, jobs, session, unit, facts))
                except InfrastructureStopError as error:
                    stop = error
                    break
    except InfrastructureStopError as error:
        if error.reason_code == OWNED_CLEANUP_UNVERIFIED or stop is None:
            stop = error
    if stop is not None and stop.reason_code == OWNED_CLEANUP_UNVERIFIED:
        # An owned tree may still write the store: record nothing more, charge the bound.
        raise stop
    reader = ctx.open_store(profile)
    try:
        for item in observed:
            _record_unit_plan(run, reader, inputs, item)
            planned.append(item.unit.unit_id)
    finally:
        release = verify_release(ctx.resources, before, resources, ctx.clock)
        end_job(
            run,
            begin,
            active_seconds=ctx.clock.monotonic() - started,
            now=ctx.clock.now(),
        )
        _cooldown(ctx, run)
    if stop is not None:
        raise stop
    if not release.returned:
        raise InfrastructureStopError(RESOURCE_RELEASE_UNVERIFIED, "planning memory did not return")


def advance_rows(run: FrozenRun, ctx: LiveContext, inputs: LiveInputs) -> dict[str, object]:
    """Offline step: plan receipts from unit plans, then fork and decision requests."""

    require_unsealed(run)
    receipts: list[str] = []
    requests: list[str] = []
    for slot in all_slots(run):
        if is_zero_call(slot) or slot.key.experiment_stratum is Stratum.PLACEMENT:
            continue
        try:
            require_row_writable(run, slot)
        except WP8EvaluationError:
            continue
        slug = slot.key.slug
        unit_plan = load_unit_plan(run, unit_id_for(slot))
        if unit_plan is None:
            continue
        case = inputs.case_for(slot)
        chain = load_receipts(run.store, slug)
        if not chain:
            append_receipt(run, plan_receipt(run, slot, unit_plan, case=case))
            receipts.append(slug)
            chain = load_receipts(run.store, slug)
        last = chain[-1][2]
        if slot.generation_phase is None or last.stage != "plan" or not row_is_open(slot, last):
            continue
        profile = run.profile(row_profile_id(slot, run.settings))
        facts = ctx.facts(profile)
        fork = load_fork_record(run, slug)
        if fork is None:
            if not run.store.exists(review_request_path(slug, "fork")):
                expectation = fork_expectation(
                    run,
                    slot,
                    unit_plan,
                    case=case,
                    capability_id=facts.capability_id,
                    qwen_provider_id=facts.qwen_provider_id,
                    qwen_model_id=facts.qwen_model_id,
                )
                if not expectation["allowed_plan_sources"]:
                    continue
                write_review_request(
                    run,
                    slug,
                    "fork",
                    expectation,
                )
                requests.append(f"{slug}.fork")
        elif not run.store.exists(review_request_path(slug, "decision")):
            write_review_request(
                run,
                slug,
                "decision",
                decision_expectation(run, slot, fork, case=case, capability_id=facts.capability_id),
            )
            requests.append(f"{slug}.decision")
    return {"phase": "advance", "plan_receipts": receipts, "review_requests": requests}


def _close_not_run(run: FrozenRun, slot: MatrixSlot, reason: str) -> None:
    append_receipt(run, make_row(run, slot, stage="execute", reason_code=reason))


def _operator(
    run: FrozenRun, ctx: LiveContext, kind: OperatorKind, profile: ProfileRecord, input_path: str
) -> OperatorOutcome:
    result = ctx.operator.run(
        kind,
        profile_path=profile.relative_path,
        input_path=input_path,
        timeout_seconds=run.settings.resources.operator_command_timeout_seconds,
    )
    return parse_operator_output(
        result.stdout,
        kind=kind,
        exit_code=result.exit_code,
        max_bytes=run.settings.resources.max_operator_output_bytes,
    )


def _open_plan_row(run: FrozenRun, slot: MatrixSlot) -> RowRecord | None:
    """The row's open plan-stage receipt, or None when it cannot fork or execute."""

    if slot.generation_phase is None or slot.key.experiment_stratum is Stratum.PLACEMENT:
        return None
    try:
        require_row_writable(run, slot)
    except WP8EvaluationError:
        return None
    chain = load_receipts(run.store, slot.key.slug)
    if not chain:
        return None
    last = chain[-1][2]
    if last.stage != "plan" or not row_is_open(slot, last):
        return None
    return last


def run_fork_phase(run: FrozenRun, ctx: LiveContext, inputs: LiveInputs) -> dict[str, object]:
    """Import each reviewer-authored fork packet through the trusted operator CLI."""

    require_unsealed(run)
    resources = run.settings.resources
    forked: list[str] = []
    refused: list[str] = []
    invalid: list[dict[str, str]] = []
    for slot in all_slots(run):
        if _open_plan_row(run, slot) is None:
            continue
        slug = slot.key.slug
        packet_path = reviewer_file_path(slug, "fork")
        if load_fork_record(run, slug) is not None or not run.store.exists(
            review_request_path(slug, "fork")
        ):
            continue
        if not run.store.exists(packet_path):
            continue
        unit_plan = load_unit_plan(run, unit_id_for(slot))
        if unit_plan is None:
            raise WP8EvaluationError(f"row {slug} has a fork request without its unit plan")
        profile = run.profile(row_profile_id(slot, run.settings))
        facts = ctx.facts(profile)
        expectation = fork_expectation(
            run,
            slot,
            unit_plan,
            case=inputs.case_for(slot),
            capability_id=facts.capability_id,
            qwen_provider_id=facts.qwen_provider_id,
            qwen_model_id=facts.qwen_model_id,
        )
        if not _same_request(load_review_request(run, slug, "fork"), expectation):
            raise WP8EvaluationError(f"row {slug} fork request differs from its frozen inputs")
        try:
            data, packet_sha = read_reviewer_file(
                run, packet_path, max_bytes=profile.max_metadata_bytes
            )
            packet = parse_fork_packet(data, max_bytes=profile.max_metadata_bytes)
            validate_fork_packet(packet, expectation)
        except WP8EvaluationError as error:
            # Nothing was consumed: the reviewer may correct the file; the row stays open.
            invalid.append(
                {"row": slug, "reason_code": REVIEWER_PACKET_INVALID, "detail": str(error)}
            )
            continue
        bound = resources.operator_command_timeout_seconds + resources.service_stop_timeout_seconds
        try:
            require_budget(run, bound, ctx.clock.now())
        except BudgetRefusedError as error:
            raise InfrastructureStopError(RUNTIME_BUDGET_EXHAUSTED, str(error)) from error
        begin = begin_job(
            run, label=f"fork:{slug}", heavy=False, bound_seconds=bound, now=ctx.clock.now()
        )
        started = ctx.clock.monotonic()
        outcome = _operator(run, ctx, "fork", profile, str(expectation["packet_path"]))
        if outcome.status == "unresolved":
            raise InfrastructureStopError(
                OPERATOR_COMMAND_UNRESOLVED, "the fork command result is unresolved"
            )
        end_job(run, begin, active_seconds=ctx.clock.monotonic() - started, now=ctx.clock.now())
        if outcome.status == "refused":
            _close_not_run(run, slot, PLAN_REVIEW_FORK_REFUSED)
            refused.append(slug)
            continue
        assert outcome.payload is not None
        record = fork_record(
            run,
            slot,
            expectation=expectation,
            packet=packet,
            packet_sha256=packet_sha,
            result=outcome.payload,
            now=ctx.clock.now(),
        )
        write_fork_record(run, record)
        # The decision request is issued only after frozen support is available.
        forked.append(slug)
    return {"phase": "fork", "forked": forked, "refused": refused, "invalid": invalid}


def run_support_preview_phase(
    run: FrozenRun, ctx: LiveContext, inputs: LiveInputs
) -> dict[str, object]:
    """Own SAM service lifecycle, freeze support and issue review requests pre-debit."""
    from .support_preview import FrozenSupportPreview

    require_unsealed(run)
    previewed: list[str] = []
    refused: list[str] = []
    failure_reasons: dict[str, str] = {}
    for slot in all_slots(run):
        if _open_plan_row(run, slot) is None:
            continue
        fork = load_fork_record(run, slot.key.slug)
        if fork is None:
            continue
        slug = slot.key.slug
        profile = run.profile(fork.profile_id)
        facts = ctx.facts(profile)
        receipt_path = f"support-previews/{slug}.json"
        if not run.store.exists(receipt_path):
            packet_path = f"support-previews/{slug}.request.json"
            packet = {
                "schema_version": "correction-support-preview-request-v1",
                "job_id": fork.child_job_id,
                "actor_id": profile.development_actor_id,
                "expected_job_etag": fork.child_etag,
                "expected_bundle_sha256": fork.review_bundle_sha256,
            }
            if not run.store.exists(packet_path):
                run.store.create_json(packet_path, packet)
            else:
                stored, _ = run.store.read_json(packet_path)
                if stored != packet:
                    raise WP8EvaluationError("support preview request changed")
            fork_data, packet_sha = read_reviewer_file(
                run, reviewer_file_path(slug, "fork"), max_bytes=profile.max_metadata_bytes
            )
            if packet_sha != fork.packet_sha256:
                raise WP8EvaluationError("preview fork packet changed")
            fork_packet = parse_fork_packet(fork_data, max_bytes=profile.max_metadata_bytes)
            regions_payload = fork_packet.reviewed_plan.get("regions", [])
            if not isinstance(regions_payload, list):
                raise WP8EvaluationError("preview fork regions are invalid")
            existing = any(
                isinstance(region, dict) and region.get("kind") == "existing"
                for region in regions_payload
            )
            specs = _support_preview_specs(run, profile, existing=existing)
            resources = run.settings.resources
            bound = (
                _service_bound(run, len(specs))
                + resources.operator_command_timeout_seconds
                + resources.resource_wait_timeout_seconds
                + resources.cancel_release_timeout_seconds
            )
            with _reserve(run, ctx, facts, specs) as reservation:
                try:
                    require_budget(run, bound, ctx.clock.now())
                except BudgetRefusedError as error:
                    raise InfrastructureStopError(RUNTIME_BUDGET_EXHAUSTED, str(error)) from error
                before = admit_resources(ctx.resources, resources, ctx.clock)
                begin = begin_job(
                    run,
                    label=f"support-preview:{slug}",
                    heavy=True,
                    bound_seconds=bound,
                    now=ctx.clock.now(),
                )
                started = ctx.clock.monotonic()
                with owned_services(
                    ctx.launcher,
                    ctx.ports,
                    resources,
                    ctx.clock,
                    specs,
                    ctx.http,
                    reservation=reservation,
                ):
                    outcome = _operator(
                        run,
                        ctx,
                        "support-preview",
                        profile,
                        run.store.project_relative(packet_path),
                    )
                release = verify_release(ctx.resources, before, resources, ctx.clock)
                end_job(
                    run, begin, active_seconds=ctx.clock.monotonic() - started, now=ctx.clock.now()
                )
            if not release.returned:
                raise InfrastructureStopError(
                    RESOURCE_RELEASE_UNVERIFIED, "preview memory did not return"
                )
            if outcome.status == "refused":
                refused.append(slug)
                failure_reasons[slug] = (
                    str(outcome.payload.get("reason_code"))
                    if outcome.payload is not None
                    else "support_preview_refused"
                )
                continue
            if outcome.status != "succeeded" or outcome.payload is None:
                raise InfrastructureStopError(
                    OPERATOR_COMMAND_UNRESOLVED, "support preview command is unresolved"
                )
            result = outcome.payload
            reader = ctx.open_store(profile)
            if reader is None or result.get("job_id") != fork.child_job_id:
                raise WP8EvaluationError("support preview durable store is unavailable")
            matches = [
                a
                for a in reader.artifacts(fork.child_job_id)
                if a.kind is CorrectionArtifactKind.SUPPORT_PREVIEW
            ]
            if (
                len(matches) != 1
                or matches[0].artifact_id != result.get("preview_artifact_id")
                or matches[0].sha256 != result.get("preview_sha256")
            ):
                raise WP8EvaluationError("support preview artifact identity differs")
            data = reader.read_artifact(matches[0].artifact_id)
            if hashlib.sha256(data).hexdigest() != matches[0].sha256:
                raise WP8EvaluationError("support preview artifact bytes differ")
            preview = validate_json_bounded(
                FrozenSupportPreview, data, strict=True, max_depth=MAX_STORED_JSON_DEPTH
            )
            if (
                preview.job_id != fork.child_job_id
                or preview.plan_sha256 != fork.plan_sha256
                or preview.config_sha256 != profile.config_sha256
            ):
                raise WP8EvaluationError("support preview manifest binding differs")
            regions: list[dict[str, object]] = []
            for index, region in enumerate(preview.regions):
                overlay_path = f"support-previews/{slug}/{index}.png"
                overlay = base64.b64decode(region.overlay_png_base64, validate=True)
                if hashlib.sha256(overlay).hexdigest() != region.overlay_sha256:
                    raise WP8EvaluationError("support preview overlay differs")
                if run.store.exists(overlay_path):
                    old = run.store.read_bytes(overlay_path, max_bytes=len(overlay))
                    if old != overlay:
                        raise WP8EvaluationError("support preview overlay changed")
                else:
                    run.store.create_bytes(overlay_path, overlay)
                regions.append(
                    {
                        "region_id": region.region_id,
                        "candidate_ids": list(region.candidate_ids),
                        "sam_response_sha256": preview.sam_response_sha256,
                        "preview_image_path": run.store.project_relative(overlay_path),
                        "envelope_sha256": region.envelope_sha256,
                        "envelope_area_pixels": region.envelope_area_pixels,
                        "envelope_box_xyxy": region.envelope_box_xyxy,
                        "reason_code": region.reason_code,
                    }
                )
            run.store.create_json(
                receipt_path,
                {
                    "preview_artifact_id": matches[0].artifact_id,
                    "preview_sha256": matches[0].sha256,
                    "preview_path": result["preview_path"],
                    "regions": regions,
                    "sam_provenance": None
                    if preview.response is None
                    else preview.response.provenance.model_dump(mode="json"),
                },
            )
        _validate_preview_receipt(run, ctx, profile, fork, slug)
        if not run.store.exists(review_request_path(slug, "decision")):
            write_review_request(
                run,
                slug,
                "decision",
                decision_expectation(
                    run, slot, fork, case=inputs.case_for(slot), capability_id=facts.capability_id
                ),
            )
        previewed.append(slug)
    return {
        "phase": "support-preview",
        "previewed": previewed,
        "refused": refused,
        "failure_reasons": failure_reasons,
    }


def _support_preview_specs(
    run: FrozenRun, profile: ProfileRecord, *, existing: bool
) -> tuple[ServiceSpec, ...]:
    if not existing:
        return ()
    resolved = load_runtime_settings(profile.relative_path, run.store.project_root)
    if runtime_config_sha256(resolved) != profile.config_sha256:
        raise WP8EvaluationError("preview runtime profile changed")
    segmentation = resolved.settings.require_segmentation()
    if segmentation.deployment_mode == "external":
        return ()
    service = segmentation.service
    if service is None or service.tls.mode != "none" or service.inbound_api_key_file is not None:
        raise WP8EvaluationError("WP8 preview requires a plain keyless owned SAM listener")
    # The owned listener is one managed endpoint (a managed section is single-endpoint).
    origin = url_origin(segmentation.endpoints[0].url)
    from .wp8_evaluation import _bind_origin

    if origin != _bind_origin(service.bind_host, service.port):
        raise WP8EvaluationError("preview SAM endpoint differs from owned listener")
    return (
        ServiceSpec(
            command=ServeCommand.SAM3,
            service_id=None,
            profile_path=profile.relative_path,
            readiness_base_url=origin,
            log_name=f"{profile.profile_id}--support-preview-sam3",
        ),
    )


def _validate_preview_receipt(
    run: FrozenRun, ctx: LiveContext, profile: ProfileRecord, fork: ForkRecord, slug: str
) -> None:
    from .support_preview import FrozenSupportPreview, canonical_json

    receipt, _ = run.store.read_json(f"support-previews/{slug}.json")
    reader = ctx.open_store(profile)
    if reader is None:
        raise WP8EvaluationError("preview store is unavailable")
    records = [
        r
        for r in reader.artifacts(fork.child_job_id)
        if r.kind is CorrectionArtifactKind.SUPPORT_PREVIEW
    ]
    if (
        len(records) != 1
        or records[0].artifact_id != receipt.get("preview_artifact_id")
        or records[0].sha256 != receipt.get("preview_sha256")
    ):
        raise WP8EvaluationError("preview receipt differs from sealed artifact")
    data = reader.read_artifact(records[0].artifact_id)
    if len(data) != records[0].size_bytes or hashlib.sha256(data).hexdigest() != records[0].sha256:
        raise WP8EvaluationError("preview sealed artifact changed")
    preview = validate_json_bounded(
        FrozenSupportPreview, data, strict=True, max_depth=MAX_STORED_JSON_DEPTH
    )
    if (
        canonical_json(preview.model_dump(mode="json")) != data
        or preview.job_id != fork.child_job_id
        or preview.plan_sha256 != fork.plan_sha256
        or preview.config_sha256 != profile.config_sha256
    ):
        raise WP8EvaluationError("preview manifest binding changed")
    regions = receipt.get("regions")
    if not isinstance(regions, list) or len(regions) != len(preview.regions):
        raise WP8EvaluationError("preview receipt regions changed")
    for index, (recorded, region) in enumerate(zip(regions, preview.regions, strict=True)):
        path = f"support-previews/{slug}/{index}.png"
        expected = {
            "region_id": region.region_id,
            "candidate_ids": list(region.candidate_ids),
            "sam_response_sha256": preview.sam_response_sha256,
            "preview_image_path": run.store.project_relative(path),
            "envelope_sha256": region.envelope_sha256,
            "envelope_area_pixels": region.envelope_area_pixels,
            "envelope_box_xyxy": None
            if region.envelope_box_xyxy is None
            else list(region.envelope_box_xyxy),
            "reason_code": region.reason_code,
        }
        if recorded != expected:
            raise WP8EvaluationError("preview receipt region changed")
        image = base64.b64decode(region.overlay_png_base64, validate=True)
        if (
            run.store.read_bytes(path, max_bytes=len(image)) != image
            or hashlib.sha256(image).hexdigest() != region.overlay_sha256
        ):
            raise WP8EvaluationError("preview image changed")


@dataclass(slots=True)
class _Dispatch:
    """What one execute attempt observed; decides the row outcome after teardown."""

    debited: bool = False
    claimed: bool = False
    not_run_reason: str | None = None
    dispatch_reason: str | None = None
    editor_input_refused: bool = False
    trigger: WatchdogTrigger | None = None
    cancel_requested: bool = False
    acknowledged: bool | None = None
    acknowledged_seconds: float | None = None
    escalated: bool = False
    exited: bool = False
    dispatched_at: float | None = None
    settled_seconds: float | None = None
    watchdog: GenerationWatchdog | None = None
    stop: InfrastructureStopError | None = None
    errors: list[str] = field(default_factory=list)


def _cancel_until_terminal(
    run: FrozenRun, ctx: LiveContext, jobs: JobsClient, job_id: str
) -> tuple[bool, float | None]:
    """Request a cancel (ETag-bound, re-read on a race) and wait for a terminal state."""

    resources = run.settings.resources
    clock = ctx.clock
    started = clock.monotonic()
    deadline = started + resources.cancel_release_timeout_seconds
    while True:
        receipt = _try_status(jobs, job_id)
        if receipt is not None and receipt.state in TERMINAL_STATES:
            return True, clock.monotonic() - started
        if receipt is not None and not receipt.cancel_requested:
            # An ETag race or a refusal is re-read and retried within the bound.
            with contextlib.suppress(LoopbackTransportError, JobsApiError, WP8LiveError):
                jobs.cancel(job_id, expected_etag=receipt.etag)
        if clock.monotonic() + resources.release_poll_interval_seconds > deadline:
            return False, None
        clock.sleep(bounded_wait(resources.release_poll_interval_seconds))


def _dispatch_and_watch(
    run: FrozenRun,
    ctx: LiveContext,
    session: ServiceSession,
    *,
    slot: MatrixSlot,
    route: RouteSettings,
    fork: ForkRecord,
    decision: HumanPlanReview,
    profile: ProfileRecord,
    facts: RouteFacts,
    baseline: StepBaseline | None,
    calibration: tuple[str, str] | None,
    state: _Dispatch,
) -> None:
    settings = run.settings
    resources = settings.resources
    clock = ctx.clock
    child = fork.child_job_id
    jobs = _jobs(ctx, run, route, facts)
    editor = _editor_origin(route)
    receipt = _status(jobs, child)
    if (
        receipt is None
        or receipt.state != "awaiting_plan_review"
        or receipt.etag != fork.child_etag
    ):
        state.not_run_reason = JOB_CHANGED_AFTER_REVIEW
        return
    before = _telemetry(ctx, run, editor)
    if before is None or not before.all_idle:
        raise InfrastructureStopError(
            STEP_TELEMETRY_UNAVAILABLE, "the editor is not idle with readable step telemetry"
        )
    watchdog = GenerationWatchdog(
        before,
        generation_timeout_seconds=settings.generation.generation_timeout_seconds,
        dispatch_deadline_seconds=facts.dispatch_timeout_seconds + facts.cleanup_timeout_seconds,
        slowdown_factor=settings.generation.step_slowdown_factor,
        baseline=baseline,
        cancel_after_seconds=(
            settings.cancel_probe.cancel_after_running_seconds
            if slot.generation_phase is GenerationPhase.CANCEL_PROBE
            else None
        ),
    )
    state.watchdog = watchdog
    # Registration may take time. Recheck immutable inputs immediately before debit.
    load_comparison(run, slot.key.slug)
    # Manual review/startup may have spent the durable deadline even when the
    # configured job budget is sound. Never debit a generation into that remainder.
    reader = ctx.open_store(profile)
    job = None if reader is None else reader.get_job(child)
    if job is None or job.etag != receipt.etag:
        raise InfrastructureStopError(JOB_CHANGED_AFTER_REVIEW, "job deadline is unverified")
    remaining = (job.deadline_at - clock.now()).total_seconds()
    required = (
        facts.candidate_timeout_seconds
        + facts.cleanup_timeout_seconds
        + resources.local_http_timeout_seconds
    )
    if remaining < required:
        state.not_run_reason = JOB_DEADLINE_INSUFFICIENT
        return
    persist_debit(
        run,
        slot=slot,
        job_id=child,
        authorization_id=decision.authorization_id,
        profile_id=profile.profile_id,
        now=clock.now(),
    )
    state.debited = True
    if calibration is not None:
        claim_baseline(
            run,
            calibration[0],
            calibration[1],
            route_id=route.route_id,
            row_slug=slot.key.slug,
            job_id=child,
            now=clock.now(),
        )
        state.claimed = True
    started = clock.monotonic()
    state.dispatched_at = started
    try:
        jobs.plan_review(
            child, authorization_id=decision.authorization_id, expected_etag=fork.child_etag
        )
    except JobsApiError:
        state.dispatch_reason = PLAN_REVIEW_DISPATCH_REFUSED
        state.stop = InfrastructureStopError(
            PLAN_REVIEW_DISPATCH_REFUSED, "the dispatch has no proven row-local refusal"
        )
        return
    except (LoopbackTransportError, WP8LiveError):
        # The dispatch may still land late: cancel before leaving an unknown request.
        state.dispatch_reason = PLAN_REVIEW_DISPATCH_AMBIGUOUS
        state.stop = InfrastructureStopError(
            PLAN_REVIEW_DISPATCH_AMBIGUOUS, "the dispatch transport outcome is unknown"
        )
        state.cancel_requested = True
        state.acknowledged, state.acknowledged_seconds = _cancel_until_terminal(
            run, ctx, jobs, child
        )
        state.escalated = not state.acknowledged
        return
    poll = resources.progress_poll_interval_seconds
    while True:
        elapsed = clock.monotonic() - started
        current = _try_status(jobs, child)
        if current is not None and current.state in CANDIDATE_STABLE_STATES:
            try:
                reader = ctx.open_store(profile)
                stored = None if reader is None else reader.get_job(child)
            except Exception as error:  # unreadable durable evidence never permits continuation
                raise InfrastructureStopError(
                    JOB_STATUS_UNAVAILABLE, "the settled child job could not be read"
                ) from error
            if stored is None or stored.job_id != child:
                raise InfrastructureStopError(
                    JOB_STATUS_UNAVAILABLE, "the settled child job could not be read"
                )
            if _editor_input_refusal(stored) is not None:
                # A listener may advance its counter before refusing without a step.
                # Durable request-local refusal evidence outranks final telemetry.
                state.editor_input_refused = True
                state.settled_seconds = elapsed
                return
            final = _telemetry(ctx, run, editor)
            decision_w = watchdog.finalize(
                final,
                elapsed,
                allow_no_generation=current.state in TERMINAL_STATES
                and current.state != "completed",
            )
            state.trigger = decision_w.trigger
            state.settled_seconds = elapsed
            return
        if not session.alive():
            state.exited = True
            return
        decision_w = (
            watchdog.observe(_telemetry(ctx, run, editor), elapsed)
            if current is not None
            else WatchdogDecision("trigger", "telemetry_unavailable")
        )
        if decision_w.action == "trigger":
            state.trigger = decision_w.trigger
            state.cancel_requested = True
            state.acknowledged, state.acknowledged_seconds = _cancel_until_terminal(
                run, ctx, jobs, child
            )
            state.escalated = not state.acknowledged
            state.settled_seconds = clock.monotonic() - started
            return
        clock.sleep(bounded_wait(poll))


def _editor_input_refusal(job: DurableCorrectionJob) -> str | None:
    """Only a stored terminal job with an exact listener input code proves refusal."""

    if job.state.value in TERMINAL_STATES and job.reason_code in EDITOR_INPUT_REFUSAL_CODES:
        return f"{EDITOR_INPUT_REFUSED}:{job.reason_code}"
    return None


def _candidate_outcome(
    state: _Dispatch, job: DurableCorrectionJob | None
) -> tuple[Outcome, str | None]:
    """Map the stored job (after teardown) to the row outcome; unknown is a failure."""

    if state.dispatch_reason is not None:
        return Outcome.FAILED, state.dispatch_reason
    if job is None:
        return Outcome.FAILED, JOB_STATUS_UNAVAILABLE
    refusal = _editor_input_refusal(job)
    if refusal is not None:
        state.editor_input_refused = True
        if state.trigger is None or state.trigger == "cancel_probe":
            return Outcome.FAILED, refusal
    job_state = job.state.value
    if state.escalated and job_state not in TERMINAL_STATES:
        return Outcome.FAILED, WATCHDOG_ESCALATED
    if state.trigger is not None and state.trigger != "cancel_probe":
        return Outcome.FAILED, WATCHDOG_TRIGGERED
    if state.exited and job_state not in CANDIDATE_STABLE_STATES:
        return Outcome.FAILED, OWNED_SERVICE_EXITED
    if job_state not in CANDIDATE_STABLE_STATES:
        return Outcome.FAILED, DISPATCH_INTERRUPTED
    if state.trigger is not None and job_state not in TERMINAL_STATES:
        # A triggered generation never leaves a reviewable candidate behind.
        return Outcome.FAILED, WATCHDOG_ESCALATED
    # A stored harness-prefixed code is not service proof of an input refusal. Every
    # other stored code keeps the legacy contract mapping (rejected, timed out, failed).
    if job.reason_code in EDITOR_INPUT_REFUSAL_REASONS:
        return Outcome.FAILED, UNMAPPED_JOB_STATE
    try:
        outcome = outcome_for_state(job_state, job.reason_code)
    except WP8ContractError:
        return Outcome.FAILED, UNMAPPED_JOB_STATE
    if outcome in _ZERO_CALL_OUTCOMES or outcome is Outcome.PLAN_READY:
        # A debited generation cannot be recorded as a zero-call stop; keep the reason.
        return Outcome.FAILED, _reason(job.reason_code)
    return outcome, None if job.reason_code is None else _reason(job.reason_code)


def _candidate_copies(
    run: FrozenRun, reader: StoreReader, slot: MatrixSlot, job_id: str
) -> list[dict[str, object]]:
    refs: list[dict[str, object]] = []
    records = sorted(
        (item for item in reader.artifacts(job_id) if item.kind in _CANDIDATE_KINDS),
        key=lambda item: (item.kind.value, item.sha256),
    )
    for record in records:
        extension = _EXTENSIONS.get(record.media_type)
        if extension is None:
            raise InfrastructureStopError(
                CANDIDATE_ARTIFACT_INVALID, f"{record.kind.value} media type is not allowed"
            )
        relative = (
            f"{CANDIDATES_DIRECTORY}/{slot.key.slug}/"
            f"{record.kind.value}-{record.sha256[:16]}.{extension}"
        )
        stored = _copy_artifact(
            run,
            reader,
            record,
            relative,
            max_bytes=MAX_CANDIDATE_ARTIFACT_BYTES,
            reason=CANDIDATE_ARTIFACT_INVALID,
        )
        refs.append(
            store_artifact_ref(
                record.kind.value,
                stored.relative_path,
                stored.sha256,
                stored.byte_count,
                record.media_type,
            ).model_dump(mode="json")
        )
    return refs


def _job_observation(
    run: FrozenRun, slot: MatrixSlot, job: DurableCorrectionJob, *, code: str
) -> dict[str, object]:
    """Bind secondary stored-job/API evidence without changing the row schema."""

    stored = run.store.create_json(
        f"{CANDIDATES_DIRECTORY}/{slot.key.slug}/observation-{code}.json",
        {
            "job_id": job.job_id,
            "state": job.state.value,
            "etag": job.etag,
            "stored_reason_code": job.reason_code,
            "service_code": job.reason_code if code == EDITOR_INPUT_REFUSED else code,
        },
    )
    return store_artifact_ref(
        "operator_output",
        stored.relative_path,
        stored.sha256,
        stored.byte_count,
        "application/json",
    ).model_dump(mode="json")


def _release_evidence(
    state: _Dispatch, job: DurableCorrectionJob | None, release: ReleaseCheck | None
) -> dict[str, object] | None:
    if release is None:
        return None
    return {
        "cancel_requested": state.cancel_requested,
        "acknowledged_seconds": state.acknowledged_seconds if state.cancel_requested else None,
        "terminal_state": "unknown" if job is None else job.state.value,
        "resources_returned": release.returned,
        "host_available_delta_bytes": release.host_available_delta_bytes,
        "gpu_used_delta_mib": release.gpu_used_delta_mib,
        "devices": list(release.devices),
        "waited_seconds": release.waited_seconds,
    }


def _write_execute_receipt(
    run: FrozenRun,
    slot: MatrixSlot,
    *,
    fork: ForkRecord,
    unit_plan: UnitPlanRecord,
    plan_row: RowRecord,
    authorization_id: str,
    profile: ProfileRecord,
    outcome: Outcome,
    reason: str | None,
    artifacts: list[dict[str, object]],
    watchdog: dict[str, object] | None,
    release: dict[str, object] | None,
    candidate_seconds: float | None,
    total_seconds: float | None,
    candidate_etag: str | None,
) -> RowRecord:
    record = make_row(
        run,
        slot,
        stage="execute",
        outcome=outcome.value,
        reason_code=reason,
        actual_lane=actual_lane_for(fork, unit_plan).value,
        generation_calls=1,
        job_id=fork.child_job_id,
        parent_job_id=fork.parent_job_id,
        authorization_id=authorization_id,
        profile_sha256=profile.bytes_sha256,
        config_sha256=profile.config_sha256,
        seed=slot.seed,
        # Decision 37 / plan section 6: every generation is operator-assisted (reviewed
        # fork and registered decision), so it is never a fully autonomous success.
        fully_autonomous_success=False,
        operator_assisted=True,
        timings={
            "planning_seconds": unit_plan.planning_seconds,
            "candidate_seconds": candidate_seconds,
            "total_seconds": total_seconds,
        },
        artifacts=artifacts,
        planning=None if plan_row.planning is None else plan_row.planning.model_dump(mode="json"),
        watchdog=watchdog,
        release=release,
    )
    append_receipt(run, record)
    if outcome is Outcome.CANDIDATE_PENDING_REVIEW:
        if candidate_etag is None:
            raise WP8EvaluationError("a pending candidate names its job ETag")
        write_review_request(
            run,
            slot.key.slug,
            "candidate",
            {
                "job_id": fork.child_job_id,
                "expected_etag": candidate_etag,
                "artifacts": artifacts,
            },
        )
    return record


def _recover_calibration(
    run: FrozenRun, route: RouteSettings, facts: RouteFacts, *, now: datetime
) -> None:
    """Recover timing from the claimed row's bound receipt, preserving old bytes."""
    baseline_id, identity = baseline_identity(route.route_id, facts.baseline_components)
    status = load_baseline(run, baseline_id, identity)
    if status.state not in {"claimed", "unusable"}:
        return
    claim = baseline_claim(run, baseline_id)
    if claim is None:
        return
    if claim.get("identity_sha256") != identity or claim.get("route_id") != route.route_id:
        raise WP8EvaluationError("calibration claim identity differs from the route")
    slug = claim.get("row_slug")
    if not isinstance(slug, str):
        raise WP8EvaluationError("calibration claim has no row")
    slot = run.slot(slug)
    debit = debit_for_row(run, slug)
    if (
        slot.key.editor_route_id != route.route_id
        or slot.generation_phase is GenerationPhase.CANCEL_PROBE
        or debit is None
        or debit.job_id != claim.get("job_id")
        or debit.profile_id != row_profile_id(slot, run.settings)
    ):
        raise WP8EvaluationError("calibration claim has no matching generation debit")
    profile = run.profile(debit.profile_id)
    for path, digest, row in load_receipts(run.store, slug):
        if row.stage != "execute":
            continue
        if (
            row.run_id != run.run_id
            or row.job_id != debit.job_id
            or row.authorization_id != debit.authorization_id
            or row.generation_calls != 1
            or row.profile_sha256 != profile.bytes_sha256
            or row.config_sha256 != profile.config_sha256
        ):
            raise WP8EvaluationError("calibration receipt differs from its claimed debit/profile")
        if row.reason_code in EDITOR_INPUT_REFUSAL_REASONS:
            return
        timings = completed_calibration(row.watchdog)
        if timings is None:
            return
        write_baseline_result(
            run,
            baseline_id,
            identity,
            route_id=route.route_id,
            source="calibration",
            worker=None,
            timings=timings,
            reason_code=None,
            row_slug=slug,
            job_id=debit.job_id,
            import_sha256=None,
            now=now,
            source_report_path=path,
            source_report_sha256=digest,
            recovered=True,
        )
        return


def _baseline_plan(
    run: FrozenRun, slot: MatrixSlot, route: RouteSettings, facts: RouteFacts, *, now: datetime
) -> tuple[StepBaseline | None, tuple[str, str] | None, bool]:
    """(frozen baseline, calibration identity, runnable) of one row's route identity."""

    baseline_id, identity = baseline_identity(route.route_id, facts.baseline_components)
    _recover_calibration(run, route, facts, now=now)
    status = load_baseline(run, baseline_id, identity)
    if status.state == "frozen":
        return status.baseline, None, True
    calibrates = (
        status.state == "absent"
        and run.settings.generation.step_baseline_policy == "first_generation_calibrates"
        # A cancel probe is cancelled on purpose, so it can never calibrate.
        and slot.generation_phase is not GenerationPhase.CANCEL_PROBE
    )
    if calibrates:
        return None, (baseline_id, identity), True
    return None, None, False


def _decision_for(
    run: FrozenRun,
    slot: MatrixSlot,
    fork: ForkRecord,
    inputs: LiveInputs,
    facts: RouteFacts,
    profile: ProfileRecord,
) -> HumanPlanReview | None:
    """The reviewer's validated plan decision, or None while it is absent."""

    slug = slot.key.slug
    if not run.store.exists(review_request_path(slug, "decision")):
        return None
    expectation = decision_expectation(
        run, slot, fork, case=inputs.case_for(slot), capability_id=facts.capability_id
    )
    if not _same_request(load_review_request(run, slug, "decision"), expectation):
        raise WP8EvaluationError(f"row {slug} decision request differs from its fork record")
    path = reviewer_file_path(slug, "decision")
    if not run.store.exists(path):
        return None
    try:
        data, _ = read_reviewer_file(run, path, max_bytes=profile.max_metadata_bytes)
        decision = parse_plan_decision(data, max_bytes=profile.max_metadata_bytes)
        validate_plan_decision(decision, expectation)
    except WP8EvaluationError as error:
        raise ReviewerFileInvalidError(str(error)) from error
    return decision


def _calibration_result(
    run: FrozenRun,
    calibration: tuple[str, str] | None,
    *,
    route: RouteSettings,
    slot: MatrixSlot,
    job_id: str,
    state: _Dispatch,
    outcome: Outcome,
    now: datetime,
) -> None:
    if calibration is None or not state.claimed:
        return
    worker = None if state.watchdog is None else state.watchdog.last
    interrupted = (
        state.editor_input_refused
        or state.trigger is not None
        or state.dispatch_reason is not None
        or (state.stop is not None and state.stop.reason_code == OWNED_CLEANUP_UNVERIFIED)
        or (
            outcome not in {Outcome.CANDIDATE_PENDING_REVIEW, Outcome.COMPLETED, Outcome.REJECTED}
            and (worker is None or not worker.completed)
        )
    )
    write_baseline_result(
        run,
        calibration[0],
        calibration[1],
        route_id=route.route_id,
        source="calibration",
        worker=worker,
        timings=None,
        reason_code=CALIBRATION_INTERRUPTED if interrupted else None,
        row_slug=slot.key.slug,
        job_id=job_id,
        import_sha256=None,
        now=now,
    )


def _execute_row(
    run: FrozenRun,
    ctx: LiveContext,
    inputs: LiveInputs,
    slot: MatrixSlot,
    plan_row: RowRecord,
    fork: ForkRecord,
) -> str:
    """Register, dispatch and watch one generation row; returns its summary status."""

    settings = run.settings
    clock = ctx.clock
    slug = slot.key.slug
    profile = run.profile(fork.profile_id)
    if profile.profile_id != row_profile_id(slot, settings):
        raise WP8EvaluationError(f"row {slug} fork names another profile")
    route = settings.route(slot.key.editor_route_id)
    facts = ctx.facts(profile)
    unit_plan = load_unit_plan(run, fork.unit_id)
    if unit_plan is None:
        raise WP8EvaluationError(f"row {slug} fork has no unit plan")
    decision = _decision_for(run, slot, fork, inputs, facts, profile)
    if decision is None:
        return "decision_absent"
    if decision.support_evidence.preview_artifact_id is not None:
        _validate_preview_receipt(run, ctx, profile, fork, slug)
    bind_comparison(run, slot, fork, decision, case=inputs.case_for(slot))
    assert slot.family is not None and slot.generation_phase is not None
    if load_ledger(run).remaining(slot.family, slot.generation_phase) < 1:
        raise WP8EvaluationError(f"row {slug} has no remaining frozen generation reservation")
    baseline, calibration, runnable = _baseline_plan(run, slot, route, facts, now=clock.now())
    if not runnable:
        baseline_id, identity = baseline_identity(route.route_id, facts.baseline_components)
        status = load_baseline(run, baseline_id, identity)
        claim = baseline_claim(run, baseline_id)
        # A claimed call without an execute receipt may still yield recoverable timing.
        pending = (
            status.state == "claimed"
            and claim is not None
            and not any(
                row.stage == "execute"
                for _, _, row in load_receipts(run.store, str(claim["row_slug"]))
            )
        )
        if not pending:
            _close_not_run(run, slot, STEP_BASELINE_MISSING)
        elif plan_row.reason_code != STEP_BASELINE_MISSING:
            # Keep a recoverable plan open but preserve the harness block in a seal.
            append_receipt(run, plan_row.model_copy(update={"reason_code": STEP_BASELINE_MISSING}))
        return STEP_BASELINE_MISSING
    specs = service_specs(
        phase_owned_services(route, "execute"),
        profile_path=profile.relative_path,
        include_editor=True,
        label=fork.child_job_id,
    )
    try:
        reservation = _reserve(run, ctx, facts, specs)
    except InfrastructureStopError:
        # Refused before any debit: the row closes not_run, like a resource refusal.
        _close_not_run(run, slot, RESIDENCY_CAP_EXCEEDED)
        raise
    with reservation:
        return _execute_reserved(
            run,
            ctx,
            slot=slot,
            route=route,
            profile=profile,
            facts=facts,
            fork=fork,
            decision=decision,
            unit_plan=unit_plan,
            plan_row=plan_row,
            baseline=baseline,
            calibration=calibration,
            specs=specs,
            reservation=reservation,
        )


def _execute_reserved(
    run: FrozenRun,
    ctx: LiveContext,
    *,
    slot: MatrixSlot,
    route: RouteSettings,
    profile: ProfileRecord,
    facts: RouteFacts,
    fork: ForkRecord,
    decision: HumanPlanReview,
    unit_plan: UnitPlanRecord,
    plan_row: RowRecord,
    baseline: StepBaseline | None,
    calibration: tuple[str, str] | None,
    specs: Sequence[ServiceSpec],
    reservation: ResidencyReservation,
) -> str:
    """Debit, register, dispatch and settle one row under its residency reservation."""

    resources = run.settings.resources
    clock = ctx.clock
    slug = slot.key.slug
    dispatch_deadline = facts.dispatch_timeout_seconds + facts.cleanup_timeout_seconds
    bound = (
        _service_bound(run, len(specs))
        + resources.operator_command_timeout_seconds
        + resources.resource_wait_timeout_seconds
        + dispatch_deadline
        + 2 * resources.cancel_release_timeout_seconds
        + resources.cooldown_seconds
    )
    try:
        require_budget(run, bound, clock.now())
    except BudgetRefusedError as error:
        _close_not_run(run, slot, RUNTIME_BUDGET_EXHAUSTED)
        raise InfrastructureStopError(RUNTIME_BUDGET_EXHAUSTED, str(error)) from error
    try:
        before: ResourceSample = admit_resources(ctx.resources, resources, clock)
    except InfrastructureStopError as error:
        if error.reason_code == RESOURCE_ADMISSION:
            _close_not_run(run, slot, RESOURCE_ADMISSION)
        raise
    begin = begin_job(
        run, label=f"execute:{slug}", heavy=True, bound_seconds=bound, now=clock.now()
    )
    started = clock.monotonic()
    decision_path = run.store.project_relative(reviewer_file_path(slug, "decision"))
    registered = _operator(run, ctx, "register", profile, decision_path)
    if registered.status == "refused":
        _close_not_run(run, slot, PLAN_REVIEW_REGISTRATION_REFUSED)
        end_job(run, begin, active_seconds=clock.monotonic() - started, now=clock.now())
        return PLAN_REVIEW_REGISTRATION_REFUSED
    payload = registered.payload
    if (
        registered.status != "succeeded"
        or payload is None
        or payload.get("authorization_id") != decision.authorization_id
        or payload.get("job_id") != fork.child_job_id
    ):
        raise InfrastructureStopError(
            OPERATOR_COMMAND_UNRESOLVED, "the registration result is unresolved"
        )
    scan_store(ctx.open_store(profile), known_job_ids=known_job_ids(run), allowed_queued=set())
    state = _Dispatch()
    try:
        with owned_services(
            ctx.launcher, ctx.ports, resources, clock, specs, ctx.http, reservation=reservation
        ) as session:
            try:
                _dispatch_and_watch(
                    run,
                    ctx,
                    session,
                    slot=slot,
                    route=route,
                    fork=fork,
                    decision=decision,
                    profile=profile,
                    facts=facts,
                    baseline=baseline,
                    calibration=calibration,
                    state=state,
                )
            except InfrastructureStopError as error:
                state.stop = error
    except InfrastructureStopError as error:
        # Raised by the session start or by its verified stop; cleanup failure dominates.
        if state.stop is None or error.reason_code == OWNED_CLEANUP_UNVERIFIED:
            state.stop = error
    cleanup_unverified = (
        state.stop is not None and state.stop.reason_code == OWNED_CLEANUP_UNVERIFIED
    )
    release: ReleaseCheck | None
    if not state.debited:
        if state.not_run_reason is not None:
            _close_not_run(run, slot, state.not_run_reason)
        if cleanup_unverified:
            assert state.stop is not None
            raise state.stop
        release = verify_release(ctx.resources, before, resources, clock)
        end_job(run, begin, active_seconds=clock.monotonic() - started, now=clock.now())
        _cooldown(ctx, run)
        if state.stop is not None:
            raise state.stop
        if not release.returned:
            raise InfrastructureStopError(RESOURCE_RELEASE_UNVERIFIED, "memory did not return")
        return state.not_run_reason or "not_dispatched"
    try:
        reader = ctx.open_store(profile)
        job = None if reader is None else reader.get_job(fork.child_job_id)
    except Exception:  # Record the debit even when final durable evidence is unreadable.
        reader, job = None, None
        if not cleanup_unverified:
            state.stop = InfrastructureStopError(
                JOB_STATUS_UNAVAILABLE, "the dispatched child job could not be read"
            )
    if job is not None and job.job_id != fork.child_job_id:
        reader, job = None, None
        if not cleanup_unverified:
            state.stop = InfrastructureStopError(
                JOB_STATUS_UNAVAILABLE, "the child job identity differs"
            )
    if cleanup_unverified:
        # An owned tree may still run: record the debited failure, copy nothing.
        _write_execute_receipt(
            run,
            slot,
            fork=fork,
            unit_plan=unit_plan,
            plan_row=plan_row,
            authorization_id=decision.authorization_id,
            profile=profile,
            outcome=Outcome.FAILED,
            reason=OWNED_CLEANUP_UNVERIFIED,
            artifacts=[],
            watchdog=None,
            release=None,
            candidate_seconds=state.settled_seconds,
            total_seconds=clock.monotonic() - started,
            candidate_etag=None,
        )
        _calibration_result(
            run,
            calibration,
            route=route,
            slot=slot,
            job_id=fork.child_job_id,
            state=state,
            outcome=Outcome.FAILED,
            now=clock.now(),
        )
        assert state.stop is not None
        raise state.stop
    release = None
    try:
        release = verify_release(ctx.resources, before, resources, clock)
    except InfrastructureStopError as error:
        if state.stop is None:
            state.stop = error
    reason: str | None
    outcome, reason = _candidate_outcome(state, job)
    artifacts: list[dict[str, object]] = []
    artifact_error: InfrastructureStopError | None = None
    if job is not None and reader is not None and job.state.value in CANDIDATE_STABLE_STATES:
        try:
            artifacts = _candidate_copies(run, reader, slot, fork.child_job_id)
        except InfrastructureStopError as error:
            artifact_error = error
            outcome, reason, artifacts = Outcome.FAILED, CANDIDATE_ARTIFACT_INVALID, []
    if job is not None and state.editor_input_refused and reason == WATCHDOG_TRIGGERED:
        artifacts.append(_job_observation(run, slot, job, code=EDITOR_INPUT_REFUSED))
    if state.stop is not None:
        outcome, reason = Outcome.FAILED, state.stop.reason_code
    elapsed = (
        None if state.dispatched_at is None else max(0.0, clock.monotonic() - state.dispatched_at)
    )
    watchdog = (
        None
        if state.watchdog is None
        else state.watchdog.evidence(
            elapsed_seconds=elapsed or 0.0,
            trigger=state.trigger,
            cancel_acknowledged=state.acknowledged if state.trigger is not None else None,
            escalated=state.escalated and state.trigger is not None,
        )
    )
    _write_execute_receipt(
        run,
        slot,
        fork=fork,
        unit_plan=unit_plan,
        plan_row=plan_row,
        authorization_id=decision.authorization_id,
        profile=profile,
        outcome=outcome,
        reason=reason,
        artifacts=artifacts,
        watchdog=watchdog,
        release=_release_evidence(state, job, release),
        candidate_seconds=state.settled_seconds,
        total_seconds=clock.monotonic() - started,
        candidate_etag=None if job is None else job.etag,
    )
    _calibration_result(
        run,
        calibration,
        route=route,
        slot=slot,
        job_id=fork.child_job_id,
        state=state,
        outcome=outcome,
        now=clock.now(),
    )
    end_job(run, begin, active_seconds=clock.monotonic() - started, now=clock.now())
    _cooldown(ctx, run)
    if state.stop is not None:
        raise state.stop
    if artifact_error is not None:
        raise artifact_error
    if job is None:
        raise InfrastructureStopError(JOB_STATUS_UNAVAILABLE, "the dispatched child job vanished")
    if release is None or not release.returned:
        raise InfrastructureStopError(RESOURCE_RELEASE_UNVERIFIED, "memory did not return")
    if state.exited:
        raise InfrastructureStopError(OWNED_SERVICE_EXITED, "an owned service exited")
    if state.escalated:
        raise InfrastructureStopError(WATCHDOG_ESCALATED, "the cancel was not acknowledged")
    if state.trigger is not None and state.trigger != "cancel_probe":
        raise InfrastructureStopError(WATCHDOG_TRIGGERED, f"watchdog {state.trigger}")
    return outcome.value


def _recover_debited(
    run: FrozenRun, ctx: LiveContext, slot: MatrixSlot, plan_row: RowRecord, fork: ForkRecord
) -> str:
    """A debit without its execute receipt: record the stored outcome, never re-dispatch."""

    profile = run.profile(fork.profile_id)
    unit_plan = load_unit_plan(run, fork.unit_id)
    if unit_plan is None:
        raise WP8EvaluationError(f"row {slot.key.slug} debit has no unit plan")
    debit = debit_for_row(run, slot.key.slug)
    assert debit is not None
    try:
        reader = ctx.open_store(profile)
        job = None if reader is None else reader.get_job(fork.child_job_id)
    except Exception:
        reader, job = None, None
    if job is not None and job.job_id != fork.child_job_id:
        reader, job = None, None
    state = _Dispatch(debited=True)
    reason: str | None
    if job is None or job.state.value in _PRE_DISPATCH_STATES:
        outcome, reason = Outcome.FAILED, DISPATCH_INTERRUPTED
    else:
        outcome, reason = _candidate_outcome(state, job)
    artifacts: list[dict[str, object]] = []
    if job is not None and reader is not None and job.state.value in CANDIDATE_STABLE_STATES:
        try:
            artifacts = _candidate_copies(run, reader, slot, fork.child_job_id)
        except InfrastructureStopError:
            outcome, reason, artifacts = Outcome.FAILED, CANDIDATE_ARTIFACT_INVALID, []
    _write_execute_receipt(
        run,
        slot,
        fork=fork,
        unit_plan=unit_plan,
        plan_row=plan_row,
        authorization_id=debit.authorization_id,
        profile=profile,
        outcome=outcome,
        reason=reason,
        artifacts=artifacts,
        watchdog=None,
        release=None,
        candidate_seconds=None,
        total_seconds=None,
        candidate_etag=None if job is None else job.etag,
    )
    route = run.settings.route(slot.key.editor_route_id)
    baseline_id, identity = baseline_identity(
        route.route_id, ctx.facts(profile).baseline_components
    )
    if load_baseline(run, baseline_id, identity).state == "claimed":
        claim = baseline_claim(run, baseline_id)
        if claim is not None and claim.get("row_slug") == slot.key.slug:
            write_baseline_result(
                run,
                baseline_id,
                identity,
                route_id=route.route_id,
                source="calibration",
                worker=None,
                timings=None,
                reason_code=CALIBRATION_INTERRUPTED,
                row_slug=slot.key.slug,
                job_id=fork.child_job_id,
                import_sha256=None,
                now=ctx.clock.now(),
            )
    return outcome.value


def run_execute_phase(
    run: FrozenRun,
    ctx: LiveContext,
    inputs: LiveInputs,
    *,
    family: EditorFamily | None = None,
) -> dict[str, object]:
    """Recover interrupted debits, then dispatch each reviewed row in frozen order."""

    require_unsealed(run)
    recovered: dict[str, str] = {}
    executed: dict[str, str] = {}
    invalid: list[dict[str, str]] = []
    candidates: list[tuple[MatrixSlot, RowRecord, ForkRecord]] = []
    for slot in all_slots(run):
        if family is not None and slot.family is not family:
            continue
        plan_row = _open_plan_row(run, slot)
        if plan_row is None:
            continue
        fork = load_fork_record(run, slot.key.slug)
        if fork is None:
            continue
        if debit_for_row(run, slot.key.slug) is not None:
            recovered[slot.key.slug] = _recover_debited(run, ctx, slot, plan_row, fork)
            continue
        candidates.append((slot, plan_row, fork))
    for slot, plan_row, fork in candidates:
        try:
            executed[slot.key.slug] = _execute_row(run, ctx, inputs, slot, plan_row, fork)
        except ReviewerFileInvalidError as error:
            # Nothing was consumed: the reviewer may correct the decision file.
            invalid.append(
                {"row": slot.key.slug, "reason_code": REVIEWER_PACKET_INVALID, "detail": str(error)}
            )
    return {"phase": "execute", "recovered": recovered, "executed": executed, "invalid": invalid}


def _review_outcome(
    decision: Literal["accept", "reject"], job: DurableCorrectionJob
) -> tuple[Outcome, str | None]:
    """Map a settled reviewed job; a rejection must end where the service puts it."""

    if decision == "accept":
        return _candidate_outcome(_Dispatch(debited=True), job)
    settled = (job.state.value, job.reason_code)
    if settled in {
        ("needs_review", CANDIDATE_ROUTES_EXHAUSTED),
        ("failed", CANDIDATE_REJECTED_BY_REVIEW),
    }:
        return Outcome.REJECTED, CANDIDATE_REJECTED_BY_REVIEW
    # Any other end after a recorded rejection is an integrity failure, never a pass.
    return Outcome.FAILED, UNMAPPED_JOB_STATE


def _settle_candidate_review(
    run: FrozenRun,
    ctx: LiveContext,
    *,
    route: RouteSettings,
    profile: ProfileRecord,
    facts: RouteFacts,
    job_id: str,
    decision: Literal["accept", "reject"],
    expected_etag: str,
    started: float,
    specs: Sequence[ServiceSpec],
    reservation: ResidencyReservation,
) -> DurableCorrectionJob | None:
    """POST one review to an owned correction-serve and wait until the job settles."""

    resources = run.settings.resources
    settle = facts.jobs_limits.request_timeout_seconds + facts.cleanup_timeout_seconds
    with owned_services(
        ctx.launcher, ctx.ports, resources, ctx.clock, specs, ctx.http, reservation=reservation
    ) as session:
        jobs = _jobs(ctx, run, route, facts)
        try:
            receipt = jobs.candidate_review(job_id, decision=decision, expected_etag=expected_etag)
        except JobsApiError as error:
            if (error.status, error.code) in REVIEW_REFUSAL_RESPONSES:
                try:
                    reader = ctx.open_store(profile)
                    stored = None if reader is None else reader.get_job(job_id)
                except Exception as read_error:
                    raise InfrastructureStopError(
                        JOB_STATUS_UNAVAILABLE, "the refused candidate job could not be read"
                    ) from read_error
                if (
                    stored is not None
                    and stored.job_id == job_id
                    and stored.state.value == "awaiting_candidate_review"
                    and stored.etag == expected_etag
                ):
                    return stored
            raise InfrastructureStopError(
                JOB_STATUS_UNAVAILABLE, "the candidate review refusal is unproven"
            ) from error
        except (LoopbackTransportError, WP8LiveError) as error:
            raise InfrastructureStopError(
                JOB_STATUS_UNAVAILABLE, "the candidate review was not acknowledged"
            ) from error
        if decision == "reject" and receipt.reason_code != CANDIDATE_REJECTED_BY_REVIEW:
            raise InfrastructureStopError(
                JOB_STATUS_UNAVAILABLE, "the service did not record the rejection"
            )
        deadline = started + settle
        while receipt.state not in TERMINAL_STATES:
            # A rejection re-queues the exhausted single-route cursor, which the service
            # settles without a generation; any other open state could generate.
            if receipt.state != "candidate_queued" or decision != "reject":
                raise InfrastructureStopError(
                    DURABLE_CANDIDATE_RESUME_PENDING,
                    "a reviewed single-route job would start another generation",
                )
            if not session.alive():
                raise InfrastructureStopError(OWNED_SERVICE_EXITED, "correction-serve exited")
            if ctx.clock.monotonic() + resources.progress_poll_interval_seconds > deadline:
                raise InfrastructureStopError(
                    JOB_STATUS_UNAVAILABLE, "the reviewed job did not settle"
                )
            ctx.clock.sleep(bounded_wait(resources.progress_poll_interval_seconds))
            current = _status(jobs, job_id)
            if current is None:
                raise InfrastructureStopError(JOB_STATUS_UNAVAILABLE, "the job vanished")
            receipt = current
    return None


def run_candidate_review_phase(
    run: FrozenRun, ctx: LiveContext, inputs: LiveInputs
) -> dict[str, object]:
    """Apply each reviewer's accept/reject through an owned correction-serve.

    A review the service already applied (the phase stopped before its receipt) is
    recorded from the stored job without a second POST; it is never re-applied.
    """

    del inputs  # candidate review needs only the stored rows and reviewer files
    require_unsealed(run)
    settings = run.settings
    reviewed: dict[str, str] = {}
    invalid: list[dict[str, str]] = []
    for slot in all_slots(run):
        if slot.generation_phase is None:
            continue
        try:
            require_row_writable(run, slot)
        except WP8EvaluationError:
            continue
        slug = slot.key.slug
        chain = load_receipts(run.store, slug)
        if not chain:
            continue
        last = chain[-1][2]
        if last.stage != "execute" or last.outcome is not Outcome.CANDIDATE_PENDING_REVIEW:
            continue
        path = reviewer_file_path(slug, "candidate")
        if not run.store.exists(path) or last.job_id is None:
            continue
        request = load_review_request(run, slug, "candidate")
        expected_etag = request.get("expected_etag")
        if request.get("job_id") != last.job_id or not isinstance(expected_etag, str):
            raise WP8EvaluationError(f"row {slug} candidate request differs from its receipt")
        profile = run.profile(row_profile_id(slot, settings))
        try:
            data, _ = read_reviewer_file(run, path, max_bytes=profile.max_metadata_bytes)
            review = parse_candidate_review(
                data,
                max_bytes=profile.max_metadata_bytes,
                max_text=settings.limits.max_review_text_characters,
            )
            if (
                review.run_id != run.run_id
                or review.row_slug != slug
                or review.job_id != last.job_id
                or review.expected_etag != expected_etag
            ):
                raise WP8EvaluationError("candidate review binds another row, job or ETag")
        except WP8EvaluationError as error:
            # Nothing was consumed: the reviewer may correct the file; the row stays open.
            invalid.append(
                {"row": slug, "reason_code": REVIEWER_PACKET_INVALID, "detail": str(error)}
            )
            continue
        route = settings.route(slot.key.editor_route_id)
        facts = ctx.facts(profile)
        reader = ctx.open_store(profile)
        job = None if reader is None else reader.get_job(last.job_id)
        if job is None:
            raise InfrastructureStopError(JOB_STATUS_UNAVAILABLE, "the candidate job is absent")
        begin: str | None = None
        refused: DurableCorrectionJob | None = None
        started = ctx.clock.monotonic()
        if job.state.value == "awaiting_candidate_review" and job.etag == expected_etag:
            settle = facts.jobs_limits.request_timeout_seconds + facts.cleanup_timeout_seconds
            # A candidate review is a durable store transition: only correction-serve runs
            # (no editor or SAM child). Its tree still owns the managed VLM, so it reserves.
            specs = service_specs(
                phase_owned_services(route, "candidate-review"),
                profile_path=profile.relative_path,
                include_editor=False,
                label=f"review-{last.job_id}",
            )
            bound = _service_bound(run, 1) + settle
            with _reserve(run, ctx, facts, specs) as reservation:
                try:
                    require_budget(run, bound, ctx.clock.now())
                except BudgetRefusedError as error:
                    raise InfrastructureStopError(RUNTIME_BUDGET_EXHAUSTED, str(error)) from error
                scan_store(reader, known_job_ids=known_job_ids(run), allowed_queued=set())
                begin = begin_job(
                    run,
                    label=f"review:{slug}",
                    heavy=False,
                    bound_seconds=bound,
                    now=ctx.clock.now(),
                )
                refused = _settle_candidate_review(
                    run,
                    ctx,
                    route=route,
                    profile=profile,
                    facts=facts,
                    job_id=last.job_id,
                    decision=review.decision,
                    expected_etag=expected_etag,
                    started=started,
                    specs=specs,
                    reservation=reservation,
                )
        elif job.state.value not in TERMINAL_STATES:
            raise InfrastructureStopError(
                JOB_STATUS_UNAVAILABLE, "the candidate job is not awaiting this review"
            )
        try:
            reader = ctx.open_store(profile)
            stored = None if reader is None else reader.get_job(last.job_id)
        except Exception as error:
            raise InfrastructureStopError(
                JOB_STATUS_UNAVAILABLE, "the reviewed job is unreadable"
            ) from error
        if stored is None or reader is None or stored.job_id != last.job_id:
            raise InfrastructureStopError(JOB_STATUS_UNAVAILABLE, "the reviewed job is unsettled")
        artifacts = [item.model_dump(mode="json") for item in last.artifacts]
        reason: str | None
        if refused is not None:
            if stored != refused:
                raise InfrastructureStopError(
                    JOB_STATUS_UNAVAILABLE, "the refused candidate job changed"
                )
            outcome, reason = Outcome.FAILED, REVIEW_REFUSED_REASON
            artifacts.append(_job_observation(run, slot, stored, code="candidate_review_invalid"))
        else:
            if stored.state.value not in TERMINAL_STATES:
                raise InfrastructureStopError(
                    JOB_STATUS_UNAVAILABLE, "the reviewed job is unsettled"
                )
            outcome, reason = _review_outcome(review.decision, stored)
            known = {str(item["relative_path"]) for item in artifacts}
            for ref in _candidate_copies(run, reader, slot, last.job_id):
                if ref["relative_path"] not in known:
                    artifacts.append(ref)
        append_receipt(
            run,
            make_row(
                run,
                slot,
                stage="review",
                outcome=outcome.value,
                reason_code=reason,
                actual_lane=last.actual_lane.value,
                generation_calls=1,
                job_id=last.job_id,
                parent_job_id=last.parent_job_id,
                authorization_id=last.authorization_id,
                profile_sha256=last.profile_sha256,
                config_sha256=last.config_sha256,
                seed=last.seed,
                fully_autonomous_success=False,
                operator_assisted=True,
                timings=last.timings.model_dump(mode="json"),
                artifacts=artifacts,
                planning=None if last.planning is None else last.planning.model_dump(mode="json"),
                watchdog=None if last.watchdog is None else last.watchdog.model_dump(mode="json"),
                release=None if last.release is None else last.release.model_dump(mode="json"),
            ),
        )
        if begin is not None:
            end_job(run, begin, active_seconds=ctx.clock.monotonic() - started, now=ctx.clock.now())
        reviewed[slug] = outcome.value
    return {"phase": "candidate-review", "reviewed": reviewed, "invalid": invalid}


def grounding_file_path(case_id: str, kind: Literal["annotation", "visual"]) -> str:
    """Reviewer-authored grounding inputs (flat: sealed directories hold only files)."""

    return f"{REVIEW_DIRECTORY}/{GROUNDING_FILE_PREFIX}{case_id}.{kind}.json"


def placement_case_ids(run: FrozenRun, inputs: LiveInputs) -> tuple[str, ...]:
    return tuple(
        case_id
        for case_id in run.settings.suite.case_ids
        if case_disposition(inputs.suite.case(case_id), ReferenceVariant.WITHOUT)[0]
        is Disposition.PLACEMENT
    )


def load_ground_record(run: FrozenRun) -> dict[str, Any] | None:
    matches = [
        name for name in run.store.list(PHASES_DIRECTORY) if name.endswith(f"-{GROUND_PHASE}.json")
    ]
    if len(matches) > 1:
        raise WP8EvaluationError("the grounding gate is recorded more than once")
    if not matches:
        return None
    value, _ = run.store.read_json(f"{PHASES_DIRECTORY}/{matches[0]}")
    if (
        not isinstance(value, dict)
        or value.get("run_id") != run.run_id
        or value.get("freeze_sha256") != run.freeze_sha256
        or not isinstance(value.get("gate"), dict)
    ):
        raise WP8EvaluationError("the grounding gate record is invalid")
    gate: dict[str, Any] = value["gate"]
    return gate


def _case_grounding(run: FrozenRun, case_id: str) -> wp8_grounding.CaseGrounding:
    """Collect one placement case's frozen plan outcome and reviewer grounding inputs."""

    unit_id = f"plan--{SUITE_ID}--{case_id}"
    record = (
        load_unit_plan(run, unit_id) if any(unit.unit_id == unit_id for unit in run.units) else None
    )
    if record is None:
        raise WP8EvaluationError(f"plan placement case {case_id} before the grounding gate")
    codes: tuple[str, ...] = ()
    if record.planning_evidence_path is not None:
        data = run.store.read_bytes(
            record.planning_evidence_path, max_bytes=run.settings.limits.max_plan_bundle_bytes
        )
        if _sha256(data) != record.planning_evidence_sha256:
            raise WP8EvaluationError(f"case {case_id} planning evidence copy changed")
        codes = wp8_grounding.placement_codes_from_evidence(
            data, max_bytes=run.settings.limits.max_plan_bundle_bytes
        )
    annotation = visual = None
    annotation_path = grounding_file_path(case_id, "annotation")
    if run.store.exists(annotation_path):
        annotation = wp8_grounding.parse_annotation(
            run.store.read_bytes(annotation_path, max_bytes=wp8_grounding.MAX_GROUNDING_INPUT_BYTES)
        )
        if annotation.run_id != run.run_id:
            raise WP8EvaluationError(f"case {case_id} annotation binds another run")
    visual_path = grounding_file_path(case_id, "visual")
    if run.store.exists(visual_path):
        visual = wp8_grounding.parse_visual_review(
            run.store.read_bytes(visual_path, max_bytes=wp8_grounding.MAX_GROUNDING_INPUT_BYTES)
        )
        if visual.run_id != run.run_id:
            raise WP8EvaluationError(f"case {case_id} visual review binds another run")
    return wp8_grounding.CaseGrounding(
        case_id=case_id,
        job_state=record.state,
        reason_code=record.reason_code,
        placement_codes=codes,
        # The review-required initial phase extracts no placement proposal; the gate records
        # that as a reachability limit, never as a pass.
        proposal=None,
        annotation=annotation,
        visual=visual,
    )


def run_ground_phase(run: FrozenRun, inputs: LiveInputs) -> dict[str, object]:
    """Record the C2 grounding gate once and close the placement continuation rows."""

    require_families_unsealed(run)
    if load_ground_record(run) is not None:
        raise WP8EvaluationError("the grounding gate is already recorded")
    ids = placement_case_ids(run, inputs)
    try:
        cases = [_case_grounding(run, case_id) for case_id in ids]
        gate = wp8_grounding.evaluate_gate(
            run.settings.c2,
            cases,
            expected_case_ids=ids,
            code_revision=wp8_grounding.c2_code_revision(),
        )
    except wp8_grounding.GroundingError as error:
        # Reviewer-authored or evidence-derived grounding input that breaks the C2
        # contract stops the phase; nothing is recorded and no row closes.
        raise WP8EvaluationError(f"grounding input is invalid: {error}") from error
    # The gate keeps its own schema identity nested; the phase owns its identity.
    record_phase(run, GROUND_PHASE, {"freeze_sha256": run.freeze_sha256, "gate": gate})
    closed: list[str] = []
    reason = str(gate["continuation_reason"])
    for slot in run.slots:
        if slot.key.experiment_stratum is not Stratum.PLACEMENT or is_zero_call(slot):
            continue
        try:
            require_row_writable(run, slot)
        except WP8EvaluationError:
            continue
        if load_receipts(run.store, slot.key.slug):
            continue
        append_receipt(run, make_row(run, slot, stage="prepare", reason_code=reason))
        closed.append(slot.key.slug)
    return {
        "phase": GROUND_PHASE,
        "status": gate["status"],
        "reason_code": gate["reason_code"],
        "closed_rows": closed,
    }


def import_step_baseline(
    run: FrozenRun, ctx: LiveContext, data: bytes, *, now: datetime
) -> StoredFile:
    """Freeze one imported step baseline whose identity matches today's profile."""

    require_unsealed(run)
    try:
        value = load_strict_json(data, max_bytes=run.settings.limits.max_baseline_import_bytes)
    except WP8ContractError as error:
        raise WP8EvaluationError("baseline import is not strict bounded JSON") from error
    keys = {
        "schema_version",
        "run_id",
        "profile_id",
        "identity_sha256",
        "source_report_path",
        "source_report_sha256",
    }
    if not isinstance(value, dict) or set(value) != keys:
        raise WP8EvaluationError("baseline import fields differ from the protocol")
    if value["schema_version"] != BASELINE_IMPORT_SCHEMA or value["run_id"] != run.run_id:
        raise WP8EvaluationError("baseline import names another schema or run")
    report = value["source_report_sha256"]
    if not isinstance(report, str) or re.fullmatch(r"[0-9a-f]{64}", report) is None:
        raise WP8EvaluationError("baseline import must bind its source report digest")
    path = value["source_report_path"]
    if not isinstance(path, str):
        raise WP8EvaluationError("baseline import must name a contained source report")
    source_bytes = read_project_file(
        run.store.project_root, path, directories={"runs"}, max_bytes=MAX_BASELINE_IMPORT_BYTES
    )
    if _sha256(source_bytes) != report:
        raise WP8EvaluationError("baseline source report digest differs")
    try:
        source = load_strict_json(source_bytes, max_bytes=MAX_BASELINE_IMPORT_BYTES)
    except WP8ContractError as error:
        raise WP8EvaluationError("baseline source is not strict bounded JSON") from error
    profile = run.profile(str(value["profile_id"]))
    route = run.settings.route(profile.route_id)
    baseline_id, identity = baseline_identity(
        route.route_id, ctx.facts(profile).baseline_components
    )
    if value["identity_sha256"] != identity:
        raise WP8EvaluationError("baseline import binds another route timing identity")
    if (
        not isinstance(source, dict)
        or set(source)
        != {
            "schema_version",
            "run_id",
            "baseline_id",
            "identity_sha256",
            "route_id",
            "status",
            "source",
            "reason_code",
            "first_step_seconds",
            "max_step_seconds",
            "tail_seconds",
            "total_steps",
            "row_slug",
            "job_id",
            "telemetry_generation",
            "import_sha256",
            "source_report_path",
            "source_report_sha256",
            "created_at",
        }
        or source.get("schema_version") != STEP_BASELINE_SCHEMA
        or source.get("source") != "calibration"
        or source.get("status") != "frozen"
        or source.get("reason_code") is not None
        or source.get("route_id") != route.route_id
        or source.get("baseline_id") != baseline_id
        or source.get("identity_sha256") != identity
        or not isinstance(source.get("job_id"), str)
        or not source.get("job_id")
        or not isinstance(source.get("row_slug"), str)
        or not source.get("row_slug")
        or type(source.get("telemetry_generation")) is not int
        or source["telemetry_generation"] < 1
        or source.get("import_sha256") is not None
        or source.get("source_report_path") is not None
        or source.get("source_report_sha256") is not None
        or not isinstance(source.get("run_id"), str)
        or not source.get("run_id")
    ):
        raise WP8EvaluationError("baseline source is not a matching versioned calibration")
    try:
        created = datetime.fromisoformat(source["created_at"])
        if created.tzinfo is None or created.utcoffset() is None:
            raise ValueError("timezone absent")
    except (TypeError, ValueError) as error:
        raise WP8EvaluationError("baseline calibration timestamp is invalid") from error
    # An operator typo must not burn the identity: incomplete timing is refused before
    # anything is written (a calibration, by contrast, records an unusable result).
    for key in ("first_step_seconds", "max_step_seconds", "tail_seconds"):
        timing = source.get(key)
        if (
            isinstance(timing, bool)
            or not isinstance(timing, (int, float))
            or not math.isfinite(timing)
            or timing <= 0
        ):
            raise WP8EvaluationError(f"baseline import {key} must be positive and finite")
    steps = source.get("total_steps")
    if isinstance(steps, bool) or not isinstance(steps, int) or steps < 1:
        raise WP8EvaluationError("baseline import total_steps must be a positive integer")
    if load_baseline(run, baseline_id, identity).state != "absent":
        raise WP8EvaluationError("this baseline identity is already claimed or frozen")
    return write_baseline_result(
        run,
        baseline_id,
        identity,
        route_id=route.route_id,
        source="imported",
        worker=None,
        timings={
            key: source[key]
            for key in ("first_step_seconds", "max_step_seconds", "tail_seconds", "total_steps")
        },
        reason_code=None,
        row_slug=None,
        job_id=None,
        import_sha256=_sha256(data),
        source_report_path=path,
        source_report_sha256=report,
        now=now,
    )


def run_live_phase(
    run: FrozenRun,
    phase: str,
    ctx: LiveContext,
    inputs: LiveInputs,
    *,
    family: EditorFamily | None = None,
) -> dict[str, object]:
    """Run one live phase; an infrastructure stop is recorded, then re-raised."""

    if phase not in LIVE_PHASES:
        raise WP8EvaluationError(f"unknown live phase {phase}")
    if family is not None and phase != "execute":
        raise WP8EvaluationError("only the execute phase takes a family filter")
    try:
        if phase == "plan":
            result = run_plan_phase(run, ctx, inputs)
            result["advance"] = advance_rows(run, ctx, inputs)
        elif phase == "fork":
            advance_rows(run, ctx, inputs)
            result = run_fork_phase(run, ctx, inputs)
        elif phase == "execute":
            advance_rows(run, ctx, inputs)
            result = run_execute_phase(run, ctx, inputs, family=family)
        elif phase == "support-preview":
            result = run_support_preview_phase(run, ctx, inputs)
        else:
            result = run_candidate_review_phase(run, ctx, inputs)
    except InfrastructureStopError as error:
        record_stop(run, phase, error)
        raise
    return result


__all__ = [
    "CANDIDATES_DIRECTORY",
    "CANDIDATE_REJECTED_BY_REVIEW",
    "CANDIDATE_ROUTES_EXHAUSTED",
    "GROUNDING_FILE_PREFIX",
    "GROUND_PHASE",
    "LIVE_PHASES",
    "PHASE_STOP",
    "WATCHDOG_TRIGGERED",
    "FixtureSources",
    "LiveContext",
    "LiveInputs",
    "ReviewerFileInvalidError",
    "RouteFacts",
    "SourceLoader",
    "advance_rows",
    "grounding_file_path",
    "import_step_baseline",
    "known_job_ids",
    "load_ground_record",
    "load_live_inputs",
    "placement_case_ids",
    "record_stop",
    "run_candidate_review_phase",
    "run_execute_phase",
    "run_fork_phase",
    "run_ground_phase",
    "run_live_phase",
    "run_plan_phase",
    "unit_request",
]
