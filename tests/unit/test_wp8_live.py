"""WP8 live phase tests: plan, fork, execute, candidate review, grounding, baseline import.

CPU only. The correction jobs API, the editor's step telemetry and the read-only durable
store are one labelled in-memory test double (``Sim``); the operator CLI, the service
launcher, the port and resource probes and the clock are labelled doubles too. Every run
record goes through a real frozen run in a project-local copy of ``configs/`` and
``prompts/``. No process, listener, GPU, model or provider runs here.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import inspect
import io
import json
import re
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from PIL import Image
from test_wp8_evaluation import (  # noqa: F401  (wp8_root fixture import)
    CAPABILITY,
    FLUX,
    NOW,
    QWEN_MODEL,
    QWEN_PROVIDER,
    ROUTE_PROFILES,
    SDXL,
    SETTINGS_PATH,
    decision_payload,
    main_unit,
    packet_payload,
    plan_unit,
    prepare,
    receipts,
    slug,
    wp8_root,
    write_settings,
)
from test_wp8_live_runtime import (
    PROPERTY,
    Child,
    FakeClock,
    Launcher,
    Ports,
    SampleProbe,
    idle,
    sample,
    snap,
    tw,
)

import image_correction
from image_correction import candidate_coordinator, wp8_grounding
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.config import load_runtime_settings
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionArtifactRecord,
    CorrectionJobState,
    DurableCorrectionJob,
)
from image_correction.correction_jobs_api import correction_api_limits_from_runtime
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.requirement_ledger import (
    LEDGER_CONTRACT_VERSION,
    ExtractionMethod,
    RequirementLedger,
)
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.support_assembly import policy_sha256
from image_correction.wp8_contracts import (
    C2_BLOCKED_REASON,
    CANDIDATE_STABLE_STATES,
    STEP_BASELINE_MISSING,
    TERMINAL_STATES,
    EditorFamily,
    Outcome,
    Stratum,
    WP8ContractError,
    outcome_for_state,
    parse_wp8_settings,
)
from image_correction.wp8_evaluation import (
    UNMAPPED_JOB_STATE,
    FrozenRun,
    ProfileRecord,
    SupplementCase,
    WP8EvaluationError,
    debit_for_row,
    is_zero_call,
    load_fork_record,
    load_review_request,
    load_unit_plan,
    persist_debit,
    reviewer_file_path,
    unit_id_for,
)
from image_correction.wp8_live import (
    CANDIDATE_REJECTED_BY_REVIEW,
    CANDIDATE_ROUTES_EXHAUSTED,
    EDITOR_INPUT_REFUSAL_CODES,
    EDITOR_INPUT_REFUSAL_REASONS,
    EDITOR_INPUT_REFUSED,
    PHASE_STOP,
    REVIEW_REFUSED_REASON,
    WATCHDOG_TRIGGERED,
    FixtureSources,
    LiveContext,
    LiveInputs,
    RouteFacts,
    _candidate_outcome,
    _Dispatch,
    _dispatch_and_watch,
    _editor_input_refusal,
    _review_outcome,
    _telemetry,
    advance_rows,
    grounding_file_path,
    import_step_baseline,
    load_ground_record,
    load_live_inputs,
    placement_case_ids,
    run_candidate_review_phase,
    run_execute_phase,
    run_fork_phase,
    run_ground_phase,
    run_live_phase,
    run_plan_phase,
    unit_request,
)
from image_correction.wp8_live_io import (
    CALIBRATION_INTERRUPTED,
    DISPATCH_INTERRUPTED,
    DURABLE_CANDIDATE_RESUME_PENDING,
    FOREIGN_DURABLE_JOB,
    JOB_CHANGED_AFTER_REVIEW,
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
    TELEMETRY_SCHEMA,
    WATCHDOG_ESCALATED,
    HttpResponse,
    InfrastructureStopError,
    LoopbackTransportError,
    TelemetrySnapshot,
)
from image_correction.wp8_live_runtime import (
    BASELINE_IMPORT_SCHEMA,
    BudgetRefusedError,
    OperatorResult,
    baseline_identity,
    begin_job,
    budget_state,
    claim_baseline,
    load_baseline,
)
from image_correction.wp8_residency import (
    RESIDENCY_CAP_EXCEEDED,
    ResidencyRegistry,
    ResidencyUnit,
    route_residency_units,
)
from tests.config_factories import EmptyQueue

WORKTREE = Path(__file__).resolve().parents[2]
SDXL_PROFILE = f"{SDXL}-plan"
C03 = slug("C03", SDXL)
C03_PROBE = slug("C03", SDXL, stratum="cancel_probe")
REVIEWER_TIME = "2026-10-03T12:20:00+00:00"
_REASON_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")


def test_suite_imports_this_worktree_source() -> None:
    assert Path(image_correction.__file__).resolve().is_relative_to(WORKTREE / "src")


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (40, 90, 160)).save(buffer, format="PNG")
    return buffer.getvalue()


PNG = _png()


@dataclasses.dataclass
class SimJob:
    """One durable job of the in-memory correction service double."""

    job_id: str
    state: str
    reason: str | None = None
    index: int = 0
    cancel: bool = False
    version: int = 1
    # Transitions applied one per status read (the service's own background progress).
    script: list[tuple[str, str | None]] = dataclasses.field(default_factory=list)

    @property
    def etag(self) -> str:
        return hashlib.sha256(f"{self.job_id}:{self.version}".encode()).hexdigest()

    def move(self, state: str, reason: str | None, *, index: int | None = None) -> None:
        self.state = state
        self.reason = reason
        if index is not None:
            self.index = index
        self.version += 1


Artifact = tuple[CorrectionArtifactKind, str, bytes]


class Sim:
    """Labelled test double: correction-serve jobs API, editor telemetry and store view.

    It answers the loopback ``HttpClient`` protocol for readiness, the jobs API and the
    step-telemetry route, and the ``StoreReader`` protocol from the same job table.
    """

    def __init__(self) -> None:
        self.jobs: dict[str, SimJob] = {}
        self.records: dict[str, list[CorrectionArtifactRecord]] = {}
        self.blobs: dict[str, bytes] = {}
        self.calls: list[str] = []
        self.plans: dict[str, tuple[list[tuple[str, str | None]], list[Artifact]]] = {}
        self.dispatch: list[tuple[str, str | None]] = [
            ("candidate_running", None),
            ("awaiting_candidate_review", None),
        ]
        self.candidate_artifacts: list[Artifact] = [
            (CorrectionArtifactKind.RAW_CANDIDATE, "image/png", PNG),
            (CorrectionArtifactKind.FINAL_REPORT, "application/json", b'{"report":"test-owned"}'),
        ]
        self.telemetry: list[TelemetrySnapshot | int] = [snap(idle(0))]
        self.telemetry_max_bytes: list[int] = []
        self.submit_status: int | None = None
        self.plan_review_response: int | Exception | None = None
        self.ignore_cancel = False
        self.accept_result: tuple[str, str | None] = (
            "needs_review",
            "evaluation_candidate_not_production_eligible",
        )
        self.reject_script: list[tuple[str, str | None]] = [
            ("needs_review", CANDIDATE_ROUTES_EXHAUSTED)
        ]
        self.foreign: list[str] = []

    # Store view (StoreReader).
    def _durable(self, job: SimJob) -> DurableCorrectionJob:
        return DurableCorrectionJob(
            job_id=job.job_id,
            actor_id="test-actor",
            request_sha256="0" * 64,
            state=CorrectionJobState(job.state),
            reason_code=job.reason,
            candidate_index=job.index,
            cancel_requested=job.cancel,
            version=job.version,
            etag=job.etag,
            created_at=NOW,
            updated_at=NOW,
            deadline_at=NOW + timedelta(hours=1),
        )

    def get_job(self, job_id: str) -> DurableCorrectionJob | None:
        job = self.jobs.get(job_id)
        return None if job is None else self._durable(job)

    def waiting_queue(self, _settings: object) -> EmptyQueue:
        return EmptyQueue()

    def runnable_jobs(self) -> tuple[DurableCorrectionJob, ...]:
        runnable = [
            self._durable(job)
            for job in self.jobs.values()
            if job.state in {"queued", "candidate_queued"}
        ]
        runnable += [self._durable(SimJob(job_id, "queued")) for job_id in self.foreign]
        return tuple(runnable)

    def artifacts(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]:
        return tuple(self.records.get(job_id, ()))

    def read_artifact(self, artifact_id: str) -> bytes:
        return self.blobs[artifact_id]

    def add_artifact(
        self, job_id: str, kind: CorrectionArtifactKind, media_type: str, data: bytes
    ) -> None:
        digest = hashlib.sha256(data).hexdigest()
        artifact_id = f"{job_id}-{kind.value}-{digest[:8]}"
        self.blobs[artifact_id] = data
        self.records.setdefault(job_id, []).append(
            CorrectionArtifactRecord(
                artifact_id=artifact_id,
                job_id=job_id,
                kind=kind,
                media_type=media_type,
                sha256=digest,
                size_bytes=len(data),
                relative_path=f"jobs/{job_id}/{kind.value}",
                created_at=NOW,
            )
        )

    # Loopback HTTP (HttpClient).
    @staticmethod
    def _json(status: int, value: object) -> HttpResponse:
        return HttpResponse(status, json.dumps(value).encode(), "application/json")

    def _receipt(self, job: SimJob, status: int) -> HttpResponse:
        return self._json(
            status,
            {
                "job_id": job.job_id,
                "state": job.state,
                "reason_code": job.reason,
                "candidate_index": job.index,
                "cancel_requested": job.cancel,
                "etag": job.etag,
                "version": job.version,
            },
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Any,
        body: bytes | None,
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> HttpResponse:
        parts = url.split("/", 3)
        route = "/" + parts[3] if len(parts) > 3 else "/"
        self.calls.append(f"{method} {route}")
        if route in {"/health", "/health/live"}:
            return self._json(200, {"status": "ok"})
        if route == "/v1/step-telemetry":
            self.telemetry_max_bytes.append(max_response_bytes)
            item = self.telemetry.pop(0) if len(self.telemetry) > 1 else self.telemetry[0]
            if isinstance(item, int):
                return self._json(item, {"error": "test_unavailable"})
            return self._json(
                200,
                {
                    "schema_version": TELEMETRY_SCHEMA,
                    "workers": [dataclasses.asdict(worker) for worker in item.workers],
                },
            )
        if route == "/v1/correction/jobs" and method == "POST":
            return self._submit(body or b"")
        match = re.fullmatch(r"/v1/correction/jobs/([^/]+)(/[a-z-]+)?", route)
        assert match is not None, route
        job_id, action = match.group(1), match.group(2)
        job = self.jobs.get(job_id)
        if job is None:
            return self._json(404, {"error": "correction_job_not_found"})
        if action is None:
            if job.script:
                job.move(*job.script.pop(0))
            return self._receipt(job, 200)
        payload = json.loads(body or b"{}")
        if action == "/plan-review":
            return self._plan_review(job, payload)
        if action == "/cancel":
            return self._cancel(job, payload)
        assert action == "/candidate-review"
        return self._candidate_review(job, payload)

    def _submit(self, body: bytes) -> HttpResponse:
        match = re.search(rb'"idempotency_key":"([A-Za-z0-9._-]+)-submit"', body)
        assert match is not None
        job_id = match.group(1).decode()
        if self.submit_status is not None:
            return self._json(self.submit_status, {"error": "test_refused"})
        states, artifacts = self.plans.get(
            job_id, ([("planning", None), ("completed", "planning_no_op")], [])
        )
        job = SimJob(job_id, "queued", script=list(states))
        self.jobs[job_id] = job
        for kind, media_type, data in artifacts:
            self.add_artifact(job_id, kind, media_type, data)
        return self._receipt(job, 202)

    def _plan_review(self, job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        if self.plan_review_response is not None:
            if isinstance(self.plan_review_response, Exception):
                raise self.plan_review_response
            return self._json(self.plan_review_response, {"error": "test_refused"})
        if payload["expected_etag"] != job.etag or job.state != "awaiting_plan_review":
            return self._json(409, {"error": "correction_job_conflict"})
        job.move("candidate_queued", None)
        job.script = list(self.dispatch)
        for kind, media_type, data in self.candidate_artifacts:
            self.add_artifact(job.job_id, kind, media_type, data)
        return self._receipt(job, 202)

    def _cancel(self, job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        if payload["expected_etag"] != job.etag:
            return self._json(409, {"error": "correction_job_conflict"})
        job.cancel = True
        if self.ignore_cancel:
            job.version += 1
        else:
            job.script.clear()
            job.move("cancelled", "cancellation_acknowledged")
        return self._receipt(job, 202)

    def _candidate_review(self, job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        if payload["expected_etag"] != job.etag or job.state != "awaiting_candidate_review":
            return self._json(409, {"error": "correction_job_conflict"})
        if payload["decision"] == "accept":
            job.move(*self.accept_result)
        else:
            job.move("candidate_queued", CANDIDATE_REJECTED_BY_REVIEW, index=job.index + 1)
            job.script = list(self.reject_script)
        return self._receipt(job, 200)


class Operator:
    """Labelled test double of the trusted operator CLI (fork imports into the Sim)."""

    def __init__(self, sim: Sim, root: Path) -> None:
        self.sim = sim
        self.root = root
        self.calls: list[tuple[str, str]] = []
        self.timeouts: list[float] = []
        self.override: dict[str, OperatorResult] = {}

    def run(
        self, kind: str, *, profile_path: str, input_path: str, timeout_seconds: float
    ) -> OperatorResult:
        self.calls.append((kind, input_path))
        self.timeouts.append(timeout_seconds)
        if kind in self.override:
            return self.override[kind]
        data = json.loads((self.root / input_path).read_bytes())
        if kind == "fork":
            child = data["child_job_id"]
            job = SimJob(child, "awaiting_plan_review")
            self.sim.jobs[child] = job
            digests = {
                name: hashlib.sha256(f"{child}-{name}".encode()).hexdigest()
                for name in (
                    "lineage_sha256",
                    "plan_sha256",
                    "review_bundle_sha256",
                    "semantic_content_sha256",
                )
            }
            digests["semantic_content_sha256"] = "a" * 64
            payload: dict[str, object] = {
                "status": "imported",
                "child_job_id": child,
                "child_etag": job.etag,
                "child_state": job.state,
                "created": True,
                "model_or_editor_invoked": False,
                **digests,
            }
        elif kind == "support-preview":
            from image_correction.support_preview import (
                PREVIEW_MEDIA_TYPE,
                FrozenSupportPreview,
                canonical_json,
            )

            packet_path = self.root / input_path
            slug_ = packet_path.name.removesuffix(".request.json")
            run_root = packet_path.parent.parent
            fork = json.loads((run_root / "forks" / f"{slug_}.json").read_bytes())
            # This phase double exercises ownership and persistence. SAM geometry is
            # covered by test_support_preview/operator over actual synthetic responses.
            preview = FrozenSupportPreview(
                schema_version="correction-support-preview-v1",
                job_id=data["job_id"],
                source_sha256="a" * 64,
                plan_sha256=fork["plan_sha256"],
                config_sha256=json.loads(
                    (run_root / "review-requests" / f"{slug_}.fork.json").read_bytes()
                )["config_sha256"],
                policy_sha256="a" * 64,
                sam_request_sha256=hashlib.sha256(b"null").hexdigest(),
                sam_response_sha256=hashlib.sha256(b"null").hexdigest(),
                response=None,
                regions=(),
            )
            encoded = canonical_json(preview.model_dump(mode="json"))
            self.sim.add_artifact(
                data["job_id"], CorrectionArtifactKind.SUPPORT_PREVIEW, PREVIEW_MEDIA_TYPE, encoded
            )
            record = self.sim.records[data["job_id"]][-1]
            payload = {
                "status": "previewed",
                "job_id": data["job_id"],
                "created": True,
                "preview_artifact_id": record.artifact_id,
                "preview_sha256": record.sha256,
                "preview_path": "runs/test-preview.blob",
                "editor_invoked": False,
            }
        else:
            payload = {
                "status": "registered",
                "authorization_id": data["authorization_id"],
                "job_id": data["job_id"],
                "created": True,
                "model_or_editor_invoked": False,
            }
        return OperatorResult(0, json.dumps(payload).encode() + b"\n")


class Sources:
    """Labelled test double of the SOURCE loader (one tiny synthetic PNG)."""

    def load(self, unit: Any) -> tuple[bytes, str]:
        return PNG, "image/png"


def route_facts(root: Path) -> Callable[[ProfileRecord], RouteFacts]:
    """Test-owned live facts; the jobs limits come from the real copied SDXL profile."""

    limits = correction_api_limits_from_runtime(load_runtime_settings(ROUTE_PROFILES[SDXL], root))

    residencies: dict[str, Any] = {}

    def facts(profile: ProfileRecord) -> RouteFacts:
        # Residency comes from the run's own generated profile, as in production (cached).
        residency = residencies.get(profile.relative_path)
        if residency is None:
            residency = route_residency_units(
                load_runtime_settings(profile.relative_path, root),
                parse_wp8_settings((root / SETTINGS_PATH).read_bytes()).route(profile.route_id),
            )
            residencies[profile.relative_path] = residency
        return RouteFacts(
            capability_id=CAPABILITY,
            qwen_provider_id=QWEN_PROVIDER,
            qwen_model_id=QWEN_MODEL,
            baseline_components={"route": profile.route_id, "test_steps": 4},
            jobs_limits=limits,
            planning_timeout_seconds=30.0,
            dispatch_timeout_seconds=600.0,
            candidate_timeout_seconds=600.0,
            cleanup_timeout_seconds=5.0,
            residency_units=residency,
        )

    return facts


@dataclasses.dataclass
class Live:
    root: Path
    run: FrozenRun
    inputs: LiveInputs
    sim: Sim
    operator: Operator
    clock: FakeClock
    log: list[str]
    ctx: LiveContext

    def with_context(self, **changes: object) -> None:
        self.ctx = dataclasses.replace(self.ctx, **changes)  # type: ignore[arg-type]


def live(root: Path, run_id: str = "t1", *, launcher: Launcher | None = None) -> Live:
    run = prepare(root, run_id)
    inputs = load_live_inputs(run, require_verified_fixtures=False)
    sim = Sim()
    operator = Operator(sim, root)
    clock = FakeClock()
    log: list[str] = []
    ctx = LiveContext(
        http=sim,
        launcher=launcher or Launcher(log),
        ports=Ports(),
        resources=SampleProbe(sample(64)),
        operator=operator,
        clock=clock.clock,
        open_store=lambda profile: sim,
        facts=route_facts(root),
        sources=Sources(),
        residency=ResidencyRegistry(),
    )
    return Live(root, run, inputs, sim, operator, clock, log, ctx)


def phase_names(run: FrozenRun) -> list[str]:
    return [name.split("-", 1)[1].removesuffix(".json") for name in run.store.list("phases")]


def c03_bundle(env: Live, *, request_id: str | None = None) -> bytes:
    """A strictly valid C03 review bundle for its shared planning unit (test-owned)."""

    case = env.inputs.suite.case("C03")
    request = unit_request(env.run, env.inputs, env.run.unit(main_unit("C03")))
    requirements: list[dict[str, Any]] = []
    violated = []
    for index, item in enumerate(case.requirements, start=1):
        requirement_id = f"plan-c03-q{index}"
        requirements.append(
            {
                "id": requirement_id,
                "kind": item.kind.value,
                "text": item.text,
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": item.source_span,
                },
                "depends_on": [],
                "status": item.expected_status.value,
                "evidence": f"Bounded fixture evidence for {item.requirement_id}.",
                "observation_type": item.expected_observation.value,
            }
        )
        if item.expected_status.value == "violated":
            violated.append(requirement_id)
    payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": requirements,
        "entities": [
            {
                "id": "plan-c03-entity",
                "description": "The visible source subject used by this contract test.",
                "visibility": "visible",
                "box_xyxy_norm": [0.1, 0.1, 0.9, 0.9],
            }
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": "plan-c03-region",
                "kind": "existing",
                "target_entity_ids": ["plan-c03-entity"],
                "sam_text": "visible source subject",
                "selection": "one",
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Ground the bounded fixture edit without adding placement evidence.",
            }
        ],
        "edits": [
            {
                "id": "plan-c03-edit",
                "requirement_ids": violated,
                "operation": "attribute",
                "target_entity_ids": ["plan-c03-entity"],
                "region_ids": ["plan-c03-region"],
                "reference_ids": [],
                "change_instruction": "Correct only the listed violated fixture requirements.",
                "preserve_content": ["All unrelated source content"],
            }
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "Strict test output validated against the real invocation context.",
    }
    context = AuditPlanValidationContext(
        original_prompt=request.original_prompt, policy=request.policy
    )
    plan = AuditPlan.validate_payload(payload, context=context)
    prompt_sha = hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
    ledger = RequirementLedger.model_validate(
        {
            "contract_version": LEDGER_CONTRACT_VERSION,
            "ledger_id": "test-ledger",
            "planner_payload_version": "3",
            "model_coverage_complete": True,
            "original_prompt_id": "original_prompt",
            "original_prompt_sha256": prompt_sha,
            "status": "complete",
            "coverage_verdict": "trusted",
            "requirements": [
                {
                    "id": item.id,
                    "model_atomic": True,
                    "kind": item.kind,
                    "text": item.text,
                    "depends_on": item.depends_on,
                    "source": {
                        "prompt_id": "original_prompt",
                        "prompt_sha256": prompt_sha,
                        "locator": "test-fixture",
                        "excerpt": item.source.span,
                        "excerpt_sha256": hashlib.sha256(item.source.span.encode()).hexdigest(),
                        "extraction_method": ExtractionMethod.LOCAL,
                        "provider_id": "labelled-c03-planner",
                    },
                }
                for item in plan.requirements
            ],
        }
    )
    bundle = CorrectionReviewBundle(
        request_id=request_id or request.request_id,
        original_prompt_id=ledger.original_prompt_id,
        original_prompt_sha256=prompt_sha,
        source_image_id=request.source_image_id,
        source_sha256=request.source_sha256,
        policy_sha256=policy_sha256(request.policy),
        ledger_sha256=ledger.sha256,
        ledger=ledger,
        audit_plan_sha256=canonical_plan_sha256(plan),
        audit_plan=plan,
        reconciliation=reconcile_audit_plan(ledger, plan),
    )
    return bundle.model_dump_json().encode("utf-8")


def preplan_except(env: Live, *keep: str) -> None:
    """Typed no-op parents for every unit except ``keep`` (they then plan live)."""

    for unit in env.run.units:
        if unit.case_id not in keep or unit.thinking_arm.value != "off":
            plan_unit(
                env.run,
                unit.unit_id,
                state="completed",
                reason="planning_no_op",
                bundle=None,
                audit_plan=None,
            )


def evidence(codes: tuple[str, ...] = ()) -> bytes:
    return json.dumps({"reason_codes": list(codes)}).encode()


# Plan phase.


def test_live_inputs_and_sources_need_a_verified_freeze(wp8_root: Path) -> None:  # noqa: F811
    run = prepare(wp8_root)
    with pytest.raises(WP8EvaluationError, match="verified the fixture bytes"):
        load_live_inputs(run, require_verified_fixtures=True)
    inputs = load_live_inputs(run, require_verified_fixtures=False)
    with pytest.raises(WP8EvaluationError, match="verified fixture bytes"):
        FixtureSources(run, inputs)


def test_fixture_sources_verify_supplement_digest_media_and_location(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    verified = dataclasses.replace(run, freeze={**run.freeze, "fixture_bytes_verified": True})
    base = load_live_inputs(run, require_verified_fixtures=False)
    target = wp8_root / "runs/fixtures/vi.png"
    target.parent.mkdir(parents=True)
    target.write_bytes(PNG)
    digest = hashlib.sha256(PNG).hexdigest()
    unit = run.unit("plan--wp9-diagnostic--vi-mug")

    def sources(max_bytes: int = len(PNG), **changes: Any) -> FixtureSources:
        case = SupplementCase(
            case_id="vi-mug",
            role="diagnostic",
            source_path="runs/fixtures/vi.png",
            prompt="a mug",
            source_sha256=digest,
            media_type="image/png",
            width=8,
            height=8,
        )
        profile = verified.settings.model_dump(mode="python")
        profile["limits"]["max_source_image_bytes"] = max_bytes
        settings = type(verified.settings).model_validate(profile)
        return FixtureSources(
            dataclasses.replace(verified, settings=settings),
            LiveInputs(base.suite, (dataclasses.replace(case, **changes),)),
        )

    assert sources().load(unit) == (PNG, "image/png")
    with pytest.raises(WP8EvaluationError, match="exceeds its byte bound"):
        sources(max_bytes=len(PNG) - 1).load(unit)
    with pytest.raises(WP8EvaluationError, match="differ from the freeze"):
        sources(source_sha256="b" * 64).load(unit)
    with pytest.raises(WP8EvaluationError, match="media type differs"):
        sources(media_type="image/jpeg").load(unit)
    with pytest.raises(WP8EvaluationError, match="not frozen"):
        sources(source_sha256=None).load(unit)
    (wp8_root / "configs/vi.png").write_bytes(PNG)
    with pytest.raises(WP8EvaluationError):
        sources(source_path="configs/vi.png").load(unit)


def test_plan_phase_records_scored_and_no_op_units_through_one_light_session(
    wp8_root: Path,  # noqa: F811
) -> None:
    from image_correction.wp8_live import _revalidate_bundle, unit_request

    env = live(wp8_root)
    preplan_except(env, "C03", "C08")
    bundle = c03_bundle(env)
    unit = env.run.unit(main_unit("C03"))
    cap = env.run.settings.limits.model_copy(update={"max_plan_bundle_bytes": len(bundle)})
    env.run = dataclasses.replace(
        env.run, settings=env.run.settings.model_copy(update={"limits": cap})
    )
    with pytest.raises(InfrastructureStopError, match="cannot be revalidated"):
        _revalidate_bundle(
            bundle, unit_request(env.run, env.inputs, unit), max_bytes=cap.max_plan_bundle_bytes - 1
        )
    c03_job = unit.job_id
    env.sim.plans[c03_job] = (
        [("planning", None), ("planning", None), ("awaiting_plan_review", None)],
        [
            (CorrectionArtifactKind.PLANNING_EVIDENCE, "application/json", evidence()),
            (CorrectionArtifactKind.PLAN_REVIEW_BUNDLE, "application/json", bundle),
        ],
    )
    c08_job = env.run.unit(main_unit("C08")).job_id
    env.sim.plans[c08_job] = (
        [("completed", "planning_no_op")],
        [(CorrectionArtifactKind.PLANNING_EVIDENCE, "application/json", evidence())],
    )
    result: Any = run_live_phase(env.run, "plan", env.ctx, env.inputs)
    assert result["planned_units"] == [main_unit("C03"), main_unit("C08")]
    # Planning starts SAM before correction; the editor stays excluded.
    assert env.log == [
        "launch:sam3-serve",
        "verify:sam3-serve",
        "launch:correction-serve",
        "verify:correction-serve",
        "stop:correction-serve:60.0",
        "stop:sam3-serve:60.0",
    ]
    record = load_unit_plan(env.run, main_unit("C03"))
    assert record is not None and record.state == "awaiting_plan_review"
    assert record.bundle_sha256 == hashlib.sha256(bundle).hexdigest()
    assert record.expectation_status == "scored" and record.recommendation == "edit"
    assert record.missing_expectations == () and record.mismatched_expectations == ()
    assert record.etag == env.sim.jobs[c03_job].etag
    no_op = load_unit_plan(env.run, main_unit("C08"))
    assert no_op is not None and no_op.expectation_status == "no_plan"
    assert no_op.bundle_sha256 is None and no_op.planning_evidence_sha256 is not None
    assert phase_names(env.run).count("job-begin") == phase_names(env.run).count("job-end") == 1
    assert env.clock.sleeps[-1] == env.run.settings.resources.cooldown_seconds
    advance = result["advance"]
    assert isinstance(advance, dict) and C03 in advance["plan_receipts"]
    assert f"{C03}.fork" in advance["review_requests"]
    # Nothing is planned twice.
    env.log.clear()
    assert run_plan_phase(env.run, env.ctx, env.inputs) == {"phase": "plan", "planned_units": []}
    assert env.log == []


def test_plan_phase_refuses_an_unrevalidatable_bundle(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    preplan_except(env, "C03")
    job_id = env.run.unit(main_unit("C03")).job_id
    env.sim.plans[job_id] = (
        [("awaiting_plan_review", None)],
        [
            (
                CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
                "application/json",
                c03_bundle(env, request_id="another-request"),
            )
        ],
    )
    with pytest.raises(InfrastructureStopError) as stopped:
        run_plan_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == PLAN_BUNDLE_INVALID
    assert load_unit_plan(env.run, main_unit("C03")) is None
    # The bounded job was closed and the resources were checked before the stop.
    assert phase_names(env.run).count("job-end") == 1


def test_plan_phase_cancels_an_unresolved_plan_and_records_the_stop(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    preplan_except(env, "C03")
    job_id = env.run.unit(main_unit("C03")).job_id
    env.sim.plans[job_id] = ([("planning", None)], [])
    with pytest.raises(InfrastructureStopError) as stopped:
        run_live_phase(env.run, "plan", env.ctx, env.inputs)
    assert stopped.value.reason_code == PLANNING_UNRESOLVED
    assert env.sim.jobs[job_id].state == "cancelled"
    assert f"POST /v1/correction/jobs/{job_id}/cancel" in env.sim.calls
    assert load_unit_plan(env.run, main_unit("C03")) is None
    stop, _ = env.run.store.read_json(f"phases/{env.run.store.list('phases')[-1]}")
    assert stop["phase"] == PHASE_STOP and stop["reason_code"] == PLANNING_UNRESOLVED
    assert stop["stopped_phase"] == "plan"


def test_plan_phase_stops_before_a_foreign_or_unacknowledged_job(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    preplan_except(env, "C03")
    env.sim.foreign.append("foreign-job")
    with pytest.raises(InfrastructureStopError) as foreign:
        run_plan_phase(env.run, env.ctx, env.inputs)
    assert foreign.value.reason_code == FOREIGN_DURABLE_JOB
    assert env.log == [] and "job-begin" not in phase_names(env.run)
    env.sim.foreign.clear()
    env.sim.submit_status = 500
    with pytest.raises(InfrastructureStopError) as refused:
        run_plan_phase(env.run, env.ctx, env.inputs)
    assert refused.value.reason_code == JOB_STATUS_UNAVAILABLE
    assert load_unit_plan(env.run, main_unit("C03")) is None


def test_plan_phase_cleanup_failure_records_nothing_and_charges_the_bound(
    wp8_root: Path,  # noqa: F811
) -> None:
    log: list[str] = []
    stuck = Child("correction-serve", log)
    stuck.stop_result = False
    env = live(wp8_root, launcher=Launcher(log, **{"correction-serve": stuck}))
    preplan_except(env, "C08")
    with pytest.raises(InfrastructureStopError) as stopped:
        run_plan_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == OWNED_CLEANUP_UNVERIFIED
    assert load_unit_plan(env.run, main_unit("C08")) is None
    names = phase_names(env.run)
    assert names.count("job-begin") == 1 and "job-end" not in names
    begin, _ = env.run.store.read_json(f"phases/{env.run.store.list('phases')[-1]}")
    assert budget_state(env.run, NOW).active_seconds == begin["bound_seconds"]


# Fork phase.


def fork_row(env: Live, row: str) -> Any:
    """Plan (typed parent), advance, import the reviewer packet, write the decision."""

    slot = env.run.slot(row)
    unit_id = unit_id_for(slot)
    if load_unit_plan(env.run, unit_id) is None:
        plan_unit(env.run, unit_id)
    advance_rows(env.run, env.ctx, env.inputs)
    request = load_review_request(env.run, row, "fork")
    env.run.store.create_bytes(
        reviewer_file_path(row, "fork"), json.dumps(packet_payload(request)).encode()
    )
    result: Any = run_fork_phase(env.run, env.ctx, env.inputs)
    assert row in result["forked"]
    from image_correction.wp8_live import run_support_preview_phase

    preview_result = run_support_preview_phase(env.run, env.ctx, env.inputs)
    assert row in preview_result["previewed"]
    decision = load_review_request(env.run, row, "decision")
    decision_body = decision_payload(decision)
    decision_body["schema_version"] = "correction-operator-review-v3"
    decision_body["support_evidence"].update(
        preview_artifact_id=decision["support_preview"]["preview_artifact_id"],
        preview_sha256=decision["support_preview"]["preview_sha256"],
    )
    case = env.inputs.suite.case(slot.key.case_id)
    decision_body["support_evidence"]["source_image_id"] = case.source.asset_id
    decision_body["support_evidence"]["source_sha256"] = case.source.sha256
    env.run.store.create_bytes(
        reviewer_file_path(row, "decision"), json.dumps(decision_body).encode()
    )
    fork = load_fork_record(env.run, row)
    assert fork is not None
    return fork


def test_fork_phase_imports_refuses_and_keeps_invalid_packets_open(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    plan_unit(env.run, main_unit("C03"))
    advance_rows(env.run, env.ctx, env.inputs)
    flux = slug("C03", FLUX)
    request = load_review_request(env.run, flux, "fork")
    wrong = {**packet_payload(request), "child_job_id": "another-child"}
    env.run.store.create_bytes(reviewer_file_path(flux, "fork"), json.dumps(wrong).encode())
    fork = fork_row(env, C03)
    assert fork.child_etag == env.sim.jobs[fork.child_job_id].etag
    assert [kind for kind, _ in env.operator.calls] == ["fork", "support-preview"]
    second: Any = run_fork_phase(env.run, env.ctx, env.inputs)
    assert second["forked"] == [] and second["invalid"][0]["row"] == flux
    assert second["invalid"][0]["reason_code"] == REVIEWER_PACKET_INVALID
    assert receipts(env.run, flux)[-1].stage == "plan"

    probe = env.run.slot(C03_PROBE)
    probe_request = load_review_request(env.run, probe.key.slug, "fork")
    env.run.store.create_bytes(
        reviewer_file_path(probe.key.slug, "fork"),
        json.dumps(packet_payload(probe_request)).encode(),
    )
    env.operator.override["fork"] = OperatorResult(
        2, b'{"status":"failed","reason":"correction_review_fork"}\n'
    )
    refused = run_fork_phase(env.run, env.ctx, env.inputs)
    assert refused["refused"] == [probe.key.slug]
    closed = receipts(env.run, probe.key.slug)[-1]
    assert closed.outcome is Outcome.NOT_RUN and closed.reason_code == PLAN_REVIEW_FORK_REFUSED
    assert debit_for_row(env.run, probe.key.slug) is None


def test_fork_phase_stops_on_an_unresolved_operator_result(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    plan_unit(env.run, main_unit("C03"))
    advance_rows(env.run, env.ctx, env.inputs)
    request = load_review_request(env.run, C03, "fork")
    env.run.store.create_bytes(
        reviewer_file_path(C03, "fork"), json.dumps(packet_payload(request)).encode()
    )
    env.operator.override["fork"] = OperatorResult(0, b"not json\n")
    with pytest.raises(InfrastructureStopError) as stopped:
        run_fork_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == OPERATOR_COMMAND_UNRESOLVED
    assert load_fork_record(env.run, C03) is None
    assert receipts(env.run, C03)[-1].stage == "plan"


# Execute phase.


@pytest.mark.parametrize(
    "code",
    [
        "openai_images_server_code_prompt_too_long",
        "openai_images_server_code_reference_too_large",
        "openai_images_server_code_reference_size_not_multiple",
        "openai_images_server_code_reference_geometry_mismatch",
    ],
)
@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("final_telemetry", ["advanced", "unavailable", "completed"])
def test_editor_input_refusal_outranks_final_telemetry_and_resumes_once(
    wp8_root: Path,  # noqa: F811
    code: str,
    frozen: bool,
    final_telemetry: str,
) -> None:
    """CPU reconstruction of vi-mug: listener counter advanced before zero-step refusal."""
    env = live(wp8_root)
    fork = fork_row(env, C03)
    if frozen:
        import_sdxl_baseline(env)
    env.sim.dispatch = [("failed", code)]
    env.sim.candidate_artifacts = []
    final = {
        "advanced": snap(idle(0, 1)),
        "unavailable": 503,
        "completed": calibrating_telemetry()[-1],
    }[final_telemetry]
    env.sim.telemetry = [snap(idle()), final]
    assert run_live_phase(env.run, "execute", env.ctx, env.inputs)["executed"] == {C03: "failed"}
    row = receipts(env.run, C03)[-1]
    assert row.reason_code == f"{EDITOR_INPUT_REFUSED}:{code}"
    assert row.outcome is Outcome.FAILED and row.generation_calls == 1
    assert row.watchdog is not None and not row.watchdog.triggered
    assert row.release is not None and not row.release.cancel_requested
    assert row.artifacts == ()
    assert f"POST /v1/correction/jobs/{fork.child_job_id}/cancel" not in env.sim.calls
    status = load_baseline(env.run, *sdxl_identity(env))
    assert status.state == ("frozen" if frozen else "unusable")
    calls = list(env.sim.calls)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {}
    assert run_candidate_review_phase(env.run, env.ctx, env.inputs)["reviewed"] == {}
    assert env.sim.calls == calls


@pytest.mark.parametrize("code", ["openai_images_server_code_unsupported", "unknown_code"])
@pytest.mark.parametrize("completed", [False, True])
def test_unknown_terminal_code_keeps_inconsistent_telemetry_stop(
    wp8_root: Path,  # noqa: F811
    code: str,
    completed: bool,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.dispatch = [("failed", code)]
    env.sim.telemetry = [
        snap(idle()),
        calibrating_telemetry()[-1] if completed else snap(idle(0, 1)),
    ]
    env.sim.candidate_artifacts = []
    if completed:
        assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {C03: "failed"}
        assert receipts(env.run, C03)[-1].reason_code == code
    else:
        with pytest.raises(InfrastructureStopError, match=WATCHDOG_TRIGGERED):
            run_execute_phase(env.run, env.ctx, env.inputs)
        assert receipts(env.run, C03)[-1].reason_code == WATCHDOG_TRIGGERED
    calls = list(env.sim.calls)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {}
    assert env.sim.calls == calls


@pytest.mark.parametrize(
    "stored",
    ["missing", "sibling", "unreadable", "persistent-unreadable", "nonterminal", "unknown"],
)
def test_api_refusal_requires_own_durable_terminal_evidence(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    stored: str,
) -> None:
    env = live(wp8_root)
    fork = fork_row(env, C03)
    code = "openai_images_server_code_prompt_too_long"
    env.sim.dispatch = [("failed", code)]
    env.sim.telemetry = [snap(idle()), snap(idle(0, 1))]
    original = env.sim.get_job

    def read(job_id: str) -> DurableCorrectionJob | None:
        job = original(job_id)
        if job is not None and job.state is CorrectionJobState.FAILED:
            if stored != "persistent-unreadable":
                monkeypatch.setattr(env.sim, "get_job", original)
            if stored in {"unreadable", "persistent-unreadable"}:
                raise OSError("test-owned store read failure")
            if stored == "missing":
                return None
            return dataclasses.replace(
                job,
                job_id="sibling" if stored == "sibling" else job_id,
                state=CorrectionJobState.CANDIDATE_RUNNING
                if stored == "nonterminal"
                else job.state,
                reason_code="unknown_code" if stored == "unknown" else job.reason_code,
            )
        return job

    monkeypatch.setattr(env.sim, "get_job", read)
    expected = (
        JOB_STATUS_UNAVAILABLE
        if stored in {"missing", "sibling", "unreadable", "persistent-unreadable"}
        else WATCHDOG_TRIGGERED
    )
    with pytest.raises(InfrastructureStopError, match=expected):
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert fork.child_job_id in env.sim.jobs
    row = receipts(env.run, C03)[-1]
    assert row.stage == "execute" and row.outcome is Outcome.FAILED
    calls = list(env.sim.calls)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {}
    assert env.sim.calls == calls


_NEAR_MISS_CODES = tuple(
    variant
    for code in sorted(EDITOR_INPUT_REFUSAL_CODES)
    for variant in (
        code.upper(),
        code.capitalize(),
        "openai_images_server_code_",
        code + "_suffix",
        code.replace("o", "\u043e"),
        " " + code,
        code + "\n",
    )
)


@pytest.mark.parametrize("code", [None, "unknown_code", "openai_images_server_error"])
def test_failed_job_preserves_legacy_stored_reason(code: str | None) -> None:
    job = Sim()._durable(SimJob("own-job", "failed", code))
    assert _candidate_outcome(_Dispatch(), job) == (Outcome.FAILED, code)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("candidate_rejected_by_gate", Outcome.REJECTED),
        ("evaluation_candidate_not_production_eligible", Outcome.REJECTED),
        ("candidate_rejected_by_review", Outcome.REJECTED),
        ("job_deadline_exceeded", Outcome.TIMED_OUT),
        ("candidate_deadline_exceeded", Outcome.TIMED_OUT),
        # A debited generation is never a zero-call outcome; the reason is kept.
        ("candidate_route_unsupported", Outcome.FAILED),
    ],
)
def test_failed_job_keeps_contract_reason_mapping(code: str, expected: Outcome) -> None:
    # Review R1 (attempt 2): a blanket failed-state branch must not bypass the contract map.
    job = Sim()._durable(SimJob("own-job", "failed", code))
    assert _candidate_outcome(_Dispatch(debited=True), job) == (expected, code)
    assert _review_outcome("accept", job) == (expected, code)


@given(
    code=st.one_of(st.sampled_from(_NEAR_MISS_CODES), st.text()).filter(
        lambda code: code not in EDITOR_INPUT_REFUSAL_CODES
    )
)
@example(code="openai_images_server_code_runtime_failed")
@example(code="editor_input_refused:openai_images_server_code_prompt_too_long")
def test_outside_allowlist_never_classifies_as_editor_input_refusal(code: str) -> None:
    sim = Sim()
    for terminal in TERMINAL_STATES:
        job = sim._durable(SimJob("own-job", terminal, code))
        assert _editor_input_refusal(job) is None
        outcome, reason = _candidate_outcome(_Dispatch(), job)
        assert reason not in EDITOR_INPUT_REFUSAL_REASONS
        assert (outcome, reason) != (Outcome.FAILED, f"{EDITOR_INPUT_REFUSED}:{code}")
    _assert_near_miss_dispatch(code)


def _assert_near_miss_dispatch(code: str) -> None:
    """Tiny labelled context drives the real dispatch loop without frozen-run I/O."""
    sim = Sim()
    job = sim._durable(SimJob("own-job", "failed", code))
    receipt = SimpleNamespace(state="awaiting_plan_review", etag=job.etag)
    resources = SimpleNamespace(local_http_timeout_seconds=1.0, progress_poll_interval_seconds=1.0)
    run = SimpleNamespace(
        settings=SimpleNamespace(
            resources=resources,
            generation=SimpleNamespace(
                generation_timeout_seconds=600.0,
                step_slowdown_factor=2.0,
            ),
        )
    )
    clock = FakeClock()
    ctx = SimpleNamespace(
        clock=clock.clock, open_store=lambda _: SimpleNamespace(get_job=lambda _: job)
    )
    state = _Dispatch()
    final_telemetry = snap(idle(0, 1))
    with (
        patch(
            "image_correction.wp8_live._jobs",
            return_value=SimpleNamespace(plan_review=lambda *a, **k: None),
        ),
        patch("image_correction.wp8_live._editor_origin", return_value="test-only"),
        patch("image_correction.wp8_live._status", return_value=receipt),
        patch(
            "image_correction.wp8_live._try_status", return_value=SimpleNamespace(state="failed")
        ),
        patch("image_correction.wp8_live._telemetry", side_effect=[snap(idle()), final_telemetry]),
        patch("image_correction.wp8_live.load_comparison"),
        patch("image_correction.wp8_live.persist_debit"),
    ):
        _dispatch_and_watch(
            run,
            ctx,
            SimpleNamespace(alive=lambda: True),
            slot=SimpleNamespace(generation_phase=None, key=SimpleNamespace(slug="test-row")),
            route=None,
            fork=SimpleNamespace(child_job_id=job.job_id, child_etag=job.etag),
            decision=SimpleNamespace(authorization_id="test-authorization"),
            profile=SimpleNamespace(profile_id="test-profile"),
            facts=SimpleNamespace(
                dispatch_timeout_seconds=1.0,
                cleanup_timeout_seconds=1.0,
                candidate_timeout_seconds=1.0,
            ),
            baseline=None,
            calibration=None,
            state=state,
        )
    assert state.debited and not state.editor_input_refused
    assert state.trigger == "telemetry_unavailable"


@pytest.mark.parametrize("code", _NEAR_MISS_CODES)
def test_near_miss_codes_take_dispatch_finalization(code: str) -> None:
    _assert_near_miss_dispatch(code)


@pytest.mark.parametrize("state", ["candidate_running", "awaiting_candidate_review"])
def test_allowlisted_code_on_open_job_never_proves_refusal(state: str) -> None:
    for code in EDITOR_INPUT_REFUSAL_CODES:
        job = Sim()._durable(SimJob("own-job", state, code))
        assert _editor_input_refusal(job) is None


def test_editor_refusal_continues_to_next_independent_row(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = live(wp8_root)
    first = fork_row(env, C03)
    next_row = slug("C06", SDXL)
    fork_row(env, next_row)
    import_sdxl_baseline(env)
    original = env.sim._plan_review

    def dispatch(job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        if job.job_id == first.child_job_id:
            env.sim.dispatch = [("failed", "openai_images_server_code_prompt_too_long")]
            env.sim.candidate_artifacts = []
            env.sim.telemetry = [snap(idle(0, 1))]
        else:
            env.sim.dispatch = [("candidate_running", None), ("awaiting_candidate_review", None)]
            env.sim.telemetry = calibrating_telemetry(2)[1:]
        return original(job, payload)

    monkeypatch.setattr(env.sim, "_plan_review", dispatch)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: "failed",
        next_row: "candidate_pending_review",
    }


def test_editor_refusal_never_calibrates_or_recovers_completed_telemetry(
    wp8_root: Path,  # noqa: F811
) -> None:
    from image_correction import wp8_live

    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.dispatch = [
        ("candidate_running", None),
        ("failed", "openai_images_server_code_prompt_too_long"),
    ]
    # Even complete history seen before the refusal cannot calibrate a refused row.
    env.sim.telemetry = [snap(idle()), calibrating_telemetry()[-1]]
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {C03: "failed"}
    row = receipts(env.run, C03)[-1]
    assert row.watchdog is not None and row.watchdog.steps_completed == 4
    assert not row.watchdog.triggered
    assert load_baseline(env.run, *sdxl_identity(env)).state == "unusable"
    route = env.run.settings.route(SDXL)
    facts = env.ctx.facts(env.run.profile(SDXL_PROFILE))
    assert wp8_live._baseline_plan(env.run, env.run.slot(C03), route, facts, now=NOW) == (
        None,
        None,
        False,
    )
    assert load_baseline(env.run, *sdxl_identity(env)).state == "unusable"


def test_editor_refusal_confirmed_after_teardown_still_prevents_calibration(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.dispatch = [("failed", "openai_images_server_code_prompt_too_long")]
    env.sim.telemetry = [snap(idle()), calibrating_telemetry()[-1]]
    original = env.sim.get_job

    def read(job_id: str) -> DurableCorrectionJob | None:
        job = original(job_id)
        if job is not None and job.state is CorrectionJobState.FAILED:
            monkeypatch.setattr(env.sim, "get_job", original)
            return dataclasses.replace(job, reason_code="unknown_code")
        return job

    monkeypatch.setattr(env.sim, "get_job", read)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {C03: "failed"}
    row = receipts(env.run, C03)[-1]
    assert row.reason_code == "editor_input_refused:openai_images_server_code_prompt_too_long"
    assert load_baseline(env.run, *sdxl_identity(env)).state == "unusable"


@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("terminal", ["needs_review", "failed", "cancelled", "timed_out"])
def test_support_stop_without_generation_keeps_reason_debit_and_calibration(
    wp8_root: Path,  # noqa: F811
    frozen: bool,
    terminal: str,
) -> None:
    """Labelled reconstruction of vi-mug's pre-editor support stop (no live replay)."""
    env = live(wp8_root)
    fork = fork_row(env, C03)
    if frozen:
        import_sdxl_baseline(env)
    env.sim.dispatch = [("candidate_running", None), (terminal, "sam_execution_failed")]
    env.sim.candidate_artifacts = [
        (
            CorrectionArtifactKind.FINAL_REPORT,
            "application/json",
            b'{"status":"needs_review","terminal_stage":"support",'
            b'"reason_codes":["sam_execution_failed"],"candidate":null}',
        ),
    ]
    env.sim.telemetry = [snap(idle(0, 0))]
    expected = "review" if terminal == "needs_review" else terminal
    assert run_live_phase(env.run, "execute", env.ctx, env.inputs)["executed"] == {C03: expected}
    row = receipts(env.run, C03)[-1]
    assert row.outcome.value == expected and row.reason_code == "sam_execution_failed"
    assert row.generation_calls == 1 and debit_for_row(env.run, C03) is not None
    assert row.watchdog is not None and not row.watchdog.triggered
    assert row.watchdog.telemetry_generation is None and row.watchdog.steps_completed == 0
    assert row.release is not None and row.release.resources_returned
    assert not row.release.cancel_requested
    assert f"POST /v1/correction/jobs/{fork.child_job_id}/cancel" not in env.sim.calls
    status = load_baseline(env.run, *sdxl_identity(env))
    assert status.state == ("frozen" if frozen else "unusable")
    assert status.reason_code == (None if frozen else CALIBRATION_INTERRUPTED)
    # No failed row is retried and no completed baseline is rebound.
    calls = len(env.sim.calls)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {}
    assert len(env.sim.calls) == calls


@pytest.mark.parametrize("terminal", ["awaiting_candidate_review", "completed"])
def test_missing_generation_history_still_stops_candidate_state(
    wp8_root: Path,  # noqa: F811
    terminal: str,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.dispatch = [(terminal, None)]
    env.sim.telemetry = [snap(idle())]
    with pytest.raises(InfrastructureStopError, match="watchdog_triggered"):
        run_execute_phase(env.run, env.ctx, env.inputs)
    row = receipts(env.run, C03)[-1]
    assert row.watchdog is not None and row.watchdog.trigger_reason == "telemetry_unavailable"
    assert row.generation_calls == 1


def test_support_stop_allows_next_independent_row_in_same_phase(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = live(wp8_root)
    first = fork_row(env, C03)
    next_row = slug("C06", SDXL)
    fork_row(env, next_row)
    import_sdxl_baseline(env)
    original = env.sim._plan_review

    def dispatch(job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        if job.job_id == first.child_job_id:
            env.sim.dispatch = [("needs_review", "sam_execution_failed")]
            env.sim.candidate_artifacts = []
            env.sim.telemetry = [snap(idle())]
        else:
            env.sim.dispatch = [("candidate_running", None), ("awaiting_candidate_review", None)]
            env.sim.candidate_artifacts = [(CorrectionArtifactKind.RAW_CANDIDATE, "image/png", PNG)]
            env.sim.telemetry = calibrating_telemetry()[1:]
        return original(job, payload)

    monkeypatch.setattr(env.sim, "_plan_review", dispatch)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: "review",
        next_row: "candidate_pending_review",
    }
    for row_slug in (C03, next_row):
        row = receipts(env.run, row_slug)[-1]
        assert row.generation_calls == 1 and row.watchdog is not None
        assert not row.watchdog.triggered
        assert row.release is not None and row.release.resources_returned


@pytest.mark.parametrize("observed_start", [False, True])
@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("poll_seconds", [1.0, 60.0])
def test_pre_step_editor_crash_stops_phase_and_retains_generation_evidence(
    wp8_root: Path,  # noqa: F811
    observed_start: bool,
    frozen: bool,
    poll_seconds: float,
) -> None:
    """Tracked Opus F1 probes: producer-shaped idle crash, with/without a startup poll."""

    def mutate(raw: dict[str, Any]) -> None:
        raw["resources"]["progress_poll_interval_seconds"] = poll_seconds

    write_settings(wp8_root, mutate)
    env = live(wp8_root)
    fork_row(env, C03)
    next_row = slug("C06", SDXL)
    fork_row(env, next_row)
    if frozen:
        import_sdxl_baseline(env)
    env.sim.candidate_artifacts = []
    env.sim.dispatch = [("candidate_running", None), ("failed", "editor_failed")]
    crashed = dataclasses.replace(idle(0, 1), seconds_since_start=0.4)
    env.sim.telemetry = [snap(idle(0, 0))]
    if observed_start:
        env.sim.telemetry.append(
            snap(tw(phase="starting", steps=0, total=None, since=0.1, first=None, max_step=None))
        )
    env.sim.telemetry.append(snap(crashed))
    with pytest.raises(InfrastructureStopError, match="watchdog_triggered"):
        run_execute_phase(env.run, env.ctx, env.inputs)
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.FAILED and row.reason_code == "watchdog_triggered"
    assert row.watchdog is not None and row.watchdog.trigger_reason == "telemetry_unavailable"
    assert row.watchdog.telemetry_generation == 1 and row.watchdog.generation_seconds == 0.4
    assert row.watchdog.steps_completed == 0
    assert row.watchdog.elapsed_seconds == poll_seconds
    assert row.generation_calls == 1 and debit_for_row(env.run, C03) is not None
    assert debit_for_row(env.run, next_row) is None
    assert row.release is not None and row.release.resources_returned
    status = load_baseline(env.run, *sdxl_identity(env))
    assert status.state == ("frozen" if frozen else "unusable")
    assert status.reason_code == (None if frozen else CALIBRATION_INTERRUPTED)


def test_fresh_slot_after_previous_row_calibrates_then_reuses_baseline(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: "candidate_pending_review"
    }
    next_row = slug("C06", SDXL)
    fork_row(env, next_row)
    dispatch: list[tuple[str, str | None]] = [("candidate_running", None)] * 3
    env.sim.dispatch = [*dispatch, ("awaiting_candidate_review", None)]
    done = tw(
        slot=7,
        phase="finishing",
        steps=4,
        call=4,
        since=6.0,
        first=1.0,
        max_step=0.5,
        tail=0.8,
        completed=True,
    )
    env.sim.telemetry = [snap(idle(0, 1)), snap(), snap(idle(7)), snap(done), snap(done)]
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        next_row: "candidate_pending_review"
    }
    row = receipts(env.run, next_row)[-1]
    assert row.watchdog is not None and row.watchdog.baseline_status == "frozen"
    assert row.watchdog.telemetry_generation == 1 and not row.watchdog.triggered


def calibrating_telemetry(generation: int = 1) -> list[TelemetrySnapshot | int]:
    return [
        snap(idle(0, generation - 1)),
        snap(tw(generation=generation, phase="denoising", steps=2, total=4, since=3.0)),
        snap(
            tw(
                generation=generation,
                phase="finishing",
                steps=4,
                total=4,
                since=6.0,
                first=1.0,
                max_step=0.5,
                tail=0.8,
                completed=True,
            )
        ),
    ]


def sdxl_identity(env: Live) -> tuple[str, str]:
    profile = env.run.profile(SDXL_PROFILE)
    return baseline_identity(SDXL, env.ctx.facts(profile).baseline_components)


def import_sdxl_baseline(env: Live) -> tuple[str, str]:
    """Freeze the SDXL step baseline from a test-owned imported receipt."""

    baseline_id, identity = sdxl_identity(env)
    imported = baseline_import_document(env)
    import_step_baseline(env.run, env.ctx, json.dumps(imported).encode(), now=NOW)
    return baseline_id, identity


def baseline_import_document(env: Live, **changes: object) -> dict[str, object]:
    baseline_id, identity = sdxl_identity(env)
    source = {
        "schema_version": "r2-wp8-step-baseline-v1",
        "run_id": "test-calibration",
        "baseline_id": baseline_id,
        "identity_sha256": identity,
        "route_id": SDXL,
        "status": "frozen",
        "source": "calibration",
        "reason_code": None,
        "row_slug": "test-row",
        "job_id": "test-job",
        "telemetry_generation": 1,
        "import_sha256": None,
        "source_report_path": None,
        "source_report_sha256": None,
        "created_at": NOW.isoformat(),
        "first_step_seconds": 1.0,
        "max_step_seconds": 0.5,
        "tail_seconds": 0.8,
        "total_steps": 4,
        **changes,
    }
    stored = env.run.store.create_json("test-calibration.json", source)
    return {
        "schema_version": BASELINE_IMPORT_SCHEMA,
        "run_id": env.run.run_id,
        "profile_id": SDXL_PROFILE,
        "identity_sha256": identity,
        "source_report_path": env.run.store.project_relative(stored.relative_path),
        "source_report_sha256": stored.sha256,
    }


def test_execute_debits_dispatches_watches_and_calibrates_once(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork = fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    result: Any = run_live_phase(env.run, "execute", env.ctx, env.inputs)
    assert result["executed"] == {C03: "candidate_pending_review"}
    assert env.operator.calls[-1][0] == "register"
    assert env.log[:6] == [
        "launch:editor-serve",
        "verify:editor-serve",
        "launch:sam3-serve",
        "verify:sam3-serve",
        "launch:correction-serve",
        "verify:correction-serve",
    ]
    debit = debit_for_row(env.run, C03)
    assert debit is not None and debit.job_id == fork.child_job_id
    row = receipts(env.run, C03)[-1]
    assert row.stage == "execute" and row.outcome is Outcome.CANDIDATE_PENDING_REVIEW
    assert row.generation_calls == 1 and row.operator_assisted
    assert not row.fully_autonomous_success
    assert {item.kind for item in row.artifacts} == {"raw_candidate", "final_report"}
    for item in row.artifacts:
        assert env.run.store.digest(item.relative_path) == (item.sha256, item.byte_count)
    assert row.watchdog is not None and not row.watchdog.triggered
    assert row.watchdog.baseline_status == "calibrating"
    assert row.release is not None and row.release.resources_returned
    request = load_review_request(env.run, C03, "candidate")
    assert request["expected_etag"] == env.sim.jobs[fork.child_job_id].etag
    status = load_baseline(env.run, *sdxl_identity(env))
    assert status.state == "frozen" and status.baseline is not None
    assert status.baseline.total_steps == 4 and status.baseline.tail_seconds == 0.8
    # Never re-dispatched: the row is no longer at its plan stage.
    calls = len(env.sim.calls)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {}
    assert len(env.sim.calls) == calls


def test_cancel_probe_needs_a_frozen_baseline_then_cancels_on_purpose(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork_row(env, C03_PROBE)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03_PROBE: STEP_BASELINE_MISSING
    }
    pending = receipts(env.run, C03_PROBE)[-1]
    assert pending.outcome is Outcome.NOT_RUN and debit_for_row(env.run, C03_PROBE) is None
    assert_sealed_baseline_missing(env, C03_PROBE)

    env = live(wp8_root, "t2")
    fork_row(env, C03_PROBE)
    baseline_id, identity = import_sdxl_baseline(env)
    env.sim.dispatch = [("candidate_running", None)] * 20
    env.sim.telemetry = [
        snap(idle(0)),
        snap(tw(generation=1, phase="denoising", steps=1, total=4, since=2.0)),
        snap(tw(generation=1, phase="denoising", steps=2, total=4, since=5.5)),
    ]
    result: Any = run_execute_phase(env.run, env.ctx, env.inputs)
    assert result["executed"] == {C03_PROBE: "cancelled"}
    row = receipts(env.run, C03_PROBE)[-1]
    assert row.watchdog is not None and row.watchdog.trigger_reason == "cancel_probe"
    assert row.watchdog.cancel_acknowledged is True and row.watchdog.baseline_status == "frozen"
    assert row.release is not None and row.release.cancel_requested
    assert load_baseline(env.run, baseline_id, identity).state == "frozen"


def test_non_default_cancel_probe_delay_and_release_poll_apply(
    wp8_root: Path,  # noqa: F811
) -> None:
    """The probe cancels at the configured 1.5 s (the 5 s example would not fire at 2 s)."""

    def mutate(raw: dict[str, Any]) -> None:
        raw["cancel_probe"]["cancel_after_running_seconds"] = 1.5
        raw["resources"]["release_poll_interval_seconds"] = 0.5

    write_settings(wp8_root, mutate)
    env = live(wp8_root)
    fork_row(env, C03_PROBE)
    import_sdxl_baseline(env)
    env.sim.dispatch = [("candidate_running", None)] * 20
    env.sim.telemetry = [
        snap(idle(0)),
        snap(tw(generation=1, phase="denoising", steps=1, total=4, since=2.0)),
    ]
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {C03_PROBE: "cancelled"}
    row = receipts(env.run, C03_PROBE)[-1]
    assert row.watchdog is not None and row.watchdog.trigger_reason == "cancel_probe"
    assert row.watchdog.steps_completed == 1 and row.watchdog.cancel_acknowledged is True
    # The cancel wait polls at the configured release interval.
    assert 0.5 in env.clock.sleeps


def test_watchdog_trigger_cancels_records_and_stops_the_phase(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    fork = fork_row(env, C03)
    env.sim.dispatch = [("candidate_running", None)] * 20
    env.sim.telemetry = [
        snap(idle(0)),
        snap(tw(generation=1, phase="denoising", steps=1, total=4, since=901.0)),
    ]
    with pytest.raises(InfrastructureStopError) as stopped:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == WATCHDOG_TRIGGERED
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.FAILED and row.generation_calls == 1
    assert row.watchdog is not None and row.watchdog.trigger_reason == "generation_deadline"
    assert env.sim.jobs[fork.child_job_id].state == "cancelled"
    status = load_baseline(env.run, *sdxl_identity(env))
    assert status.state == "unusable" and status.reason_code == CALIBRATION_INTERRUPTED

    next_row = slug("C06", SDXL)
    fork_row(env, next_row)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        next_row: STEP_BASELINE_MISSING,
    }
    assert_sealed_baseline_missing(env, next_row)
    assert phase_names(env.run).count("job-begin") == phase_names(env.run).count("job-end")


def test_non_default_generation_deadline_and_slowdown_factor_apply(
    wp8_root: Path,  # noqa: F811
) -> None:
    """600 s and 2x come from the profile; the example's 900 s and 3x would not fire here."""

    def mutate(raw: dict[str, Any]) -> None:
        raw["generation"]["generation_timeout_seconds"] = 600.0
        raw["generation"]["step_slowdown_factor"] = 2.0

    write_settings(wp8_root, mutate)
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.dispatch = [("candidate_running", None)] * 20
    env.sim.telemetry = [snap(idle(0)), snap(tw(generation=1, since=601.0))]
    with pytest.raises(InfrastructureStopError) as deadline:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert deadline.value.reason_code == WATCHDOG_TRIGGERED
    row = receipts(env.run, C03)[-1]
    assert row.watchdog is not None and row.watchdog.trigger_reason == "generation_deadline"
    assert row.watchdog.generation_deadline_seconds == 600.0

    env = live(wp8_root, "t2")
    fork_row(env, C03)
    import_sdxl_baseline(env)  # frozen max step 0.5 s: 2x is 1.0 s, 3x would be 1.5 s
    env.sim.dispatch = [("candidate_running", None)] * 20
    env.sim.telemetry = [
        snap(idle(0)),
        snap(tw(generation=1, since=3.0, in_phase=0.2, first=1.0, max_step=1.2)),
    ]
    with pytest.raises(InfrastructureStopError) as stalled:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert stalled.value.reason_code == WATCHDOG_TRIGGERED
    row = receipts(env.run, C03)[-1]
    assert row.watchdog is not None and row.watchdog.trigger_reason == "step_stall"
    assert row.watchdog.step_slowdown_factor == 2.0
    assert row.watchdog.baseline_status == "frozen"


def test_unacknowledged_cancel_escalates(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.ignore_cancel = True
    env.sim.dispatch = [("candidate_running", None)] * 200
    env.sim.telemetry = [snap(idle(0)), snap(tw(generation=1, since=901.0))]
    with pytest.raises(InfrastructureStopError) as stopped:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == WATCHDOG_ESCALATED
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.FAILED and row.reason_code == WATCHDOG_ESCALATED
    assert row.watchdog is not None and row.watchdog.escalated
    assert row.watchdog.cancel_acknowledged is False and not row.artifacts


@pytest.mark.parametrize(
    ("response", "reason", "cancelled"),
    [
        (409, PLAN_REVIEW_DISPATCH_REFUSED, False),
        (503, PLAN_REVIEW_DISPATCH_REFUSED, False),
        (LoopbackTransportError("ReadTimeout"), PLAN_REVIEW_DISPATCH_AMBIGUOUS, True),
    ],
    ids=["unknown-conflict", "server-error", "ambiguous"],
)
def test_a_debited_dispatch_that_did_not_start_is_a_failed_generation(
    wp8_root: Path,  # noqa: F811
    response: int | Exception,
    reason: str,
    cancelled: bool,
) -> None:
    env = live(wp8_root)
    fork = fork_row(env, C03)
    env.sim.plan_review_response = response
    with pytest.raises(InfrastructureStopError, match=reason):
        run_execute_phase(env.run, env.ctx, env.inputs)
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.FAILED and row.reason_code == reason
    assert row.generation_calls == 1 and debit_for_row(env.run, C03) is not None
    cancel = f"POST /v1/correction/jobs/{fork.child_job_id}/cancel"
    assert (cancel in env.sim.calls) is cancelled
    status = load_baseline(env.run, *sdxl_identity(env))
    assert status.state == "unusable" and status.reason_code == CALIBRATION_INTERRUPTED


def test_an_owned_service_exit_fails_the_generation_and_stops(wp8_root: Path) -> None:  # noqa: F811
    log: list[str] = []
    editor = Child("editor-serve", log, exit_after=2)
    env = live(wp8_root, launcher=Launcher(log, **{"editor-serve": editor}))
    fork_row(env, C03)
    env.sim.dispatch = [("candidate_running", None)] * 20
    env.sim.telemetry = [snap(idle(0)), snap(tw(generation=1, since=2.0))]
    with pytest.raises(InfrastructureStopError) as stopped:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == OWNED_SERVICE_EXITED
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.FAILED and row.reason_code == OWNED_SERVICE_EXITED


def test_transport_ambiguous_dispatch_that_landed_cancels_receipts_and_skips(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = live(wp8_root)
    fork = fork_row(env, C03)
    original = env.sim._plan_review

    def landed(job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        original(job, payload)
        assert job.state == "candidate_queued"
        raise LoopbackTransportError("test-owned reply lost after dispatch")

    monkeypatch.setattr(env.sim, "_plan_review", landed)
    with pytest.raises(InfrastructureStopError, match=PLAN_REVIEW_DISPATCH_AMBIGUOUS):
        run_execute_phase(env.run, env.ctx, env.inputs)
    row = receipts(env.run, C03)[-1]
    assert row.stage == "execute" and row.reason_code == PLAN_REVIEW_DISPATCH_AMBIGUOUS
    assert row.release is not None and row.release.cancel_requested
    assert row.release.terminal_state == "cancelled"
    assert env.sim.jobs[fork.child_job_id].cancel
    calls = list(env.sim.calls)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {}
    assert env.sim.calls == calls


def test_real_watchdog_retains_label_and_secondary_refusal(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.dispatch = [("candidate_running", None)] * 20
    env.sim.candidate_artifacts = []
    env.sim.telemetry = [snap(idle()), 503]
    code = sorted(EDITOR_INPUT_REFUSAL_CODES)[0]

    def cancel_to_refusal(job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        job.script.clear()
        job.cancel = True
        job.move("failed", code)
        return env.sim._receipt(job, 200)

    monkeypatch.setattr(env.sim, "_cancel", cancel_to_refusal)
    with pytest.raises(InfrastructureStopError, match=WATCHDOG_TRIGGERED):
        run_execute_phase(env.run, env.ctx, env.inputs)
    row = receipts(env.run, C03)[-1]
    assert row.reason_code == WATCHDOG_TRIGGERED and row.watchdog.triggered
    proof, _ = env.run.store.read_json(row.artifacts[-1].relative_path)
    assert proof["stored_reason_code"] == code and proof["state"] == "failed"
    assert proof["service_code"] == code
    assert load_baseline(env.run, *sdxl_identity(env)).state == "unusable"


def test_cleanup_failure_after_the_debit_records_a_failure_without_copies(
    wp8_root: Path,  # noqa: F811
) -> None:
    log: list[str] = []
    stuck = Child("correction-serve", log)
    stuck.stop_result = False
    env = live(wp8_root, launcher=Launcher(log, **{"correction-serve": stuck}))
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    with pytest.raises(InfrastructureStopError) as stopped:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == OWNED_CLEANUP_UNVERIFIED
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.FAILED and row.reason_code == OWNED_CLEANUP_UNVERIFIED
    assert not row.artifacts
    assert not (env.root / env.run.run_root_relative / "candidates").exists()
    # The fork job closed; the execute job stays open and is charged its whole bound.
    names = phase_names(env.run)
    assert names[-1] == "job-begin" and names.count("job-begin") == names.count("job-end") + 1


def test_pre_dispatch_refusals_never_debit(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    fork = fork_row(env, C03)
    env.sim.jobs[fork.child_job_id].move("awaiting_plan_review", None)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: JOB_CHANGED_AFTER_REVIEW
    }
    assert receipts(env.run, C03)[-1].outcome is Outcome.NOT_RUN
    assert debit_for_row(env.run, C03) is None

    env = live(wp8_root, "t2")
    fork_row(env, C03)
    env.operator.override["register"] = OperatorResult(
        2, b'{"status":"failed","reason":"correction_review_registration"}\n'
    )
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: PLAN_REVIEW_REGISTRATION_REFUSED
    }
    assert env.log == [] and debit_for_row(env.run, C03) is None

    env = live(wp8_root, "t3")
    fork_row(env, C03)
    env.sim.telemetry = [snap(tw(generation=1))]
    with pytest.raises(InfrastructureStopError) as busy:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert busy.value.reason_code == STEP_TELEMETRY_UNAVAILABLE
    assert receipts(env.run, C03)[-1].stage == "plan" and debit_for_row(env.run, C03) is None
    names = phase_names(env.run)
    assert names.count("job-begin") == names.count("job-end") == 3  # fork, preview, execute

    env = live(wp8_root, "t4")
    fork_row(env, C03)
    env.operator.override["register"] = OperatorResult(1, b"")
    with pytest.raises(InfrastructureStopError) as unresolved:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert unresolved.value.reason_code == OPERATOR_COMMAND_UNRESOLVED
    assert receipts(env.run, C03)[-1].stage == "plan" and env.log == []


def test_budget_and_admission_refusals_close_the_row_and_stop(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    fork_row(env, C03)
    total = env.run.settings.budget.total_active_runtime_seconds
    begin_job(env.run, label="test-owned", heavy=True, bound_seconds=total - 1.0, now=NOW)
    with pytest.raises(InfrastructureStopError) as budget:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert budget.value.reason_code == RUNTIME_BUDGET_EXHAUSTED
    assert receipts(env.run, C03)[-1].reason_code == RUNTIME_BUDGET_EXHAUSTED

    env = live(wp8_root, "t2")
    fork_row(env, C03)
    env.with_context(resources=SampleProbe(sample(1)))
    with pytest.raises(InfrastructureStopError) as admission:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert admission.value.reason_code == RESOURCE_ADMISSION
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.NOT_RUN and row.reason_code == RESOURCE_ADMISSION
    assert env.log == [] and debit_for_row(env.run, C03) is None


def test_imported_only_policy_without_a_baseline_never_dispatches(
    wp8_root: Path,  # noqa: F811
) -> None:
    def imported_only(raw: dict[str, Any]) -> None:
        raw["generation"]["step_baseline_policy"] = "imported_only"

    write_settings(wp8_root, imported_only)
    env = live(wp8_root)
    fork_row(env, C03)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: STEP_BASELINE_MISSING
    }
    assert env.log == [] and env.operator.calls[-1][0] == "support-preview"
    assert receipts(env.run, C03)[-1].stage == "execute"
    assert_sealed_baseline_missing(env, C03)
    assert debit_for_row(env.run, C03) is None


def test_completed_first_generation_calibrates_even_when_result_requires_review(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    env.sim.dispatch = [
        ("candidate_running", None),
        ("needs_review", "candidate_outcome_not_retry_safe"),
    ]
    result = run_execute_phase(env.run, env.ctx, env.inputs)
    assert result["executed"] == {C03: "review"}
    assert load_baseline(env.run, *sdxl_identity(env)).state == "frozen"


@pytest.mark.parametrize("leak", ["process", "gpu"])
def test_host_release_tolerance_never_waives_owned_process_or_gpu_leak(
    wp8_root: Path,  # noqa: F811
    leak: str,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    if leak == "process":
        log: list[str] = []
        child = Child("correction-serve", log)
        child.stop_result = False
        env.with_context(launcher=Launcher(log, **{"correction-serve": child}))
    before = sample(64, (0, 1000 * (1 << 20)), (1, 500 * (1 << 20)))
    after = dataclasses.replace(
        before,
        host_available_bytes=before.host_available_bytes - 1_131_249_664,
        devices=((0, 1000 * (1 << 20)), (1, (565 if leak == "gpu" else 500) * (1 << 20))),
    )
    env.with_context(resources=SampleProbe(before, after))
    with pytest.raises(InfrastructureStopError) as stopped:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == (
        OWNED_CLEANUP_UNVERIFIED if leak == "process" else RESOURCE_RELEASE_UNVERIFIED
    )


@pytest.mark.parametrize("prior_result", ["claimed", "unusable"])
def test_resume_recovers_completed_calibration_without_rebinding_or_redispatch(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    prior_result: str,
) -> None:
    import image_correction.wp8_live as module

    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    original = module._calibration_result
    with monkeypatch.context() as patch:
        if prior_result == "claimed":
            patch.setattr(module, "_calibration_result", lambda *args, **kwargs: None)
        else:

            def old_result(*args, **kwargs):
                kwargs["state"].dispatch_reason = "old-post-generation-refusal"
                original(*args, **kwargs)

            patch.setattr(module, "_calibration_result", old_result)
        run_execute_phase(env.run, env.ctx, env.inputs)
    baseline_id, identity = sdxl_identity(env)
    old_paths = env.run.store.list("baselines")
    old_bytes = {
        path: env.run.store.read_bytes(f"baselines/{path}", max_bytes=2_097_152)
        for path in old_paths
    }
    before = len(env.sim.calls)
    route = env.run.settings.route(SDXL)
    facts = env.ctx.facts(env.run.profile(SDXL_PROFILE))
    baseline, calibration, runnable = module._baseline_plan(
        env.run,
        env.run.slot(C03),
        route,
        facts,
        now=NOW,
    )
    assert runnable and baseline is not None and calibration is None
    assert load_baseline(env.run, baseline_id, identity).state == "frozen"
    assert len(env.sim.calls) == before
    for path, data in old_bytes.items():
        assert env.run.store.read_bytes(f"baselines/{path}", max_bytes=2_097_152) == data
    recovered_path = f"baselines/{baseline_id}--recovered.json"
    value, _ = env.run.store.read_json(recovered_path)
    chain = module.load_receipts(env.run.store, C03)
    assert value["source_report_path"] == chain[-1][0]
    assert value["source_report_sha256"] == chain[-1][1]
    assert module._baseline_plan(env.run, env.run.slot(C03), route, facts, now=NOW)[2]


@given(
    steps=st.integers(0, 20),
    triggered=st.booleans(),
    calibrating=st.booleans(),
    generation_seconds=st.sampled_from([None, 0.0, 282.7, 900.0, 900.1]),
    first=st.sampled_from([None, 0.0, 22.7]),
    maximum=st.sampled_from([None, 0.0, 11.5]),
    tail=st.sampled_from([None, 0.0, 34.7]),
    generation=st.sampled_from([None, 1, 2]),
)
@example(
    steps=20,
    triggered=False,
    calibrating=True,
    generation_seconds=282.7,
    first=22.7,
    maximum=11.5,
    tail=34.7,
    generation=1,
)
@example(
    steps=20,
    triggered=False,
    calibrating=True,
    generation_seconds=900.0,
    first=22.7,
    maximum=11.5,
    tail=34.7,
    generation=1,
)
def test_baseline_resume_property_only_complete_untriggered_timing_freezes(
    steps: int,
    triggered: bool,
    calibrating: bool,
    generation_seconds: float | None,
    first: float | None,
    maximum: float | None,
    tail: float | None,
    generation: int | None,
) -> None:
    from image_correction.wp8_contracts import WatchdogEvidence
    from image_correction.wp8_live import completed_calibration

    evidence = WatchdogEvidence(
        generation_deadline_seconds=900.0,
        elapsed_seconds=400.0,
        generation_seconds=generation_seconds,
        triggered=triggered,
        trigger_reason="generation_deadline" if triggered else None,
        baseline_status="calibrating" if calibrating else "frozen",
        baseline_sha256=None if calibrating else "a" * 64,
        step_slowdown_factor=3.0,
        telemetry_generation=generation,
        steps_completed=steps,
        total_steps=20,
        first_step_seconds=first,
        max_step_seconds=maximum,
        tail_seconds=tail,
        cancel_acknowledged=None,
        escalated=False,
    )
    expected = (
        calibrating
        and not triggered
        and generation is not None
        and steps == 20
        and generation_seconds is not None
        and 0 < generation_seconds <= 900
        and all(value is not None and value > 0 for value in (first, maximum, tail))
    )
    assert (completed_calibration(evidence) is not None) == expected


@pytest.mark.parametrize(
    "kind,field,value",
    [
        ("claim", "identity_sha256", "0" * 64),
        ("claim", "route_id", "another-route"),
        ("claim", "job_id", "another-job"),
        ("row", "run_id", "another-run"),
        ("row", "job_id", "another-job"),
        ("row", "authorization_id", "another-authorization"),
        ("row", "profile_sha256", "0" * 64),
        ("row", "config_sha256", "0" * 64),
        ("row", "generation_calls", 0),
        ("debit", "profile_id", "another-profile"),
    ],
)
def test_resume_calibration_refuses_sibling_binding_tampering(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    field: str,
    value: object,
) -> None:
    import image_correction.wp8_live as module

    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    with monkeypatch.context() as patch:
        patch.setattr(module, "_calibration_result", lambda *args, **kwargs: None)
        run_execute_phase(env.run, env.ctx, env.inputs)
    baseline_id, _identity = sdxl_identity(env)
    paths = {
        "claim": f"baselines/{baseline_id}--claim.json",
        "row": module.load_receipts(env.run.store, C03)[-1][0],
        "debit": "debits/" + env.run.store.list("debits")[0],
    }
    path = paths[kind]
    document, _ = env.run.store.read_json(path)
    document[field] = value
    env.run.store.path(path).write_bytes(module.canonical_json(document))
    with pytest.raises(WP8EvaluationError):
        module._baseline_plan(
            env.run,
            env.run.slot(C03),
            env.run.settings.route(SDXL),
            env.ctx.facts(env.run.profile(SDXL_PROFILE)),
            now=NOW,
        )
    assert not env.run.store.exists(f"baselines/{baseline_id}--recovered.json")


@pytest.mark.parametrize("change", ["triggered", "incomplete", "missing_tail", "late"])
def test_resume_terminal_missing_calibration_closes_row_without_dispatch(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    import image_correction.wp8_live as module

    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    with monkeypatch.context() as patch:
        patch.setattr(module, "_calibration_result", lambda *args, **kwargs: None)
        run_execute_phase(env.run, env.ctx, env.inputs)
    path = module.load_receipts(env.run.store, C03)[-1][0]
    document, _ = env.run.store.read_json(path)
    changes = {
        "triggered": {"triggered": True, "trigger_reason": "generation_deadline"},
        "incomplete": {"steps_completed": 3},
        "missing_tail": {"tail_seconds": None},
        "late": {"generation_seconds": 901.0},
    }
    document["watchdog"].update(changes[change])
    env.run.store.path(path).write_bytes(module.canonical_json(document))
    before = len(env.sim.calls)
    baseline, calibration, runnable = module._baseline_plan(
        env.run,
        env.run.slot(C03),
        env.run.settings.route(SDXL),
        env.ctx.facts(env.run.profile(SDXL_PROFILE)),
        now=NOW,
    )
    assert not runnable and baseline is None and calibration is None
    assert len(env.sim.calls) == before
    next_row = slug("C06", SDXL)
    fork_row(env, next_row)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        next_row: STEP_BASELINE_MISSING,
    }
    assert receipts(env.run, next_row)[-1].stage == "execute"
    assert_sealed_baseline_missing(env, next_row)
    assert debit_for_row(env.run, next_row) is None


@pytest.mark.parametrize("family", list(EditorFamily))
def test_all_family_spent_job_deadline_refuses_before_debit_or_calibration(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    family: EditorFamily,
) -> None:
    import image_correction.wp8_live as module
    from image_correction.wp8_live_io import JOB_DEADLINE_INSUFFICIENT

    env = live(wp8_root)
    fork = fork_row(env, C03)
    slot = env.run.slot(C03)
    profile = env.run.profile(SDXL_PROFILE)
    facts = env.ctx.facts(profile)
    # Labelled route/deadline double at the real pre-dispatch boundary; no Qwen load.
    route = env.run.settings.route(SDXL).model_copy(update={"family": family})
    decision = module._decision_for(env.run, slot, fork, env.inputs, facts, profile)
    assert decision is not None
    module.bind_comparison(env.run, slot, fork, decision, case=env.inputs.case_for(slot))
    env.sim.telemetry = calibrating_telemetry()
    durable = env.sim._durable
    monkeypatch.setattr(
        env.sim,
        "_durable",
        lambda job: dataclasses.replace(
            durable(job),
            deadline_at=NOW + timedelta(seconds=300),
        ),
    )
    state = module._Dispatch()
    module._dispatch_and_watch(
        env.run,
        env.ctx,
        SimpleNamespace(alive=lambda: True),
        slot=slot,
        route=route,
        fork=fork,
        decision=decision,
        profile=profile,
        facts=facts,
        baseline=None,
        calibration=sdxl_identity(env),
        state=state,
    )
    assert state.not_run_reason == JOB_DEADLINE_INSUFFICIENT
    assert not state.debited and not state.claimed and debit_for_row(env.run, C03) is None


def test_qwen_remaining_deadline_does_not_count_support_and_reference_twice(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.wp8_live as module

    env = live(wp8_root)
    fork = fork_row(env, C03)
    slot = env.run.slot(C03)
    profile = env.run.profile(SDXL_PROFILE)
    facts = dataclasses.replace(env.ctx.facts(profile), dispatch_timeout_seconds=2000.0)
    route = env.run.settings.route(SDXL).model_copy(update={"family": EditorFamily.QWEN_IMAGE_2_1})
    decision = module._decision_for(env.run, slot, fork, env.inputs, facts, profile)
    assert decision is not None
    module.bind_comparison(env.run, slot, fork, decision, case=env.inputs.case_for(slot))
    env.sim.telemetry = calibrating_telemetry()
    durable = env.sim._durable
    # Inclusive boundary: candidate 600 + cleanup 5 + configured local HTTP 5.
    monkeypatch.setattr(
        env.sim,
        "_durable",
        lambda job: dataclasses.replace(
            durable(job),
            deadline_at=NOW + timedelta(seconds=610),
        ),
    )
    state = module._Dispatch()
    module._dispatch_and_watch(
        env.run,
        env.ctx,
        SimpleNamespace(alive=lambda: True),
        slot=slot,
        route=route,
        fork=fork,
        decision=decision,
        profile=profile,
        facts=facts,
        baseline=None,
        calibration=sdxl_identity(env),
        state=state,
    )
    assert state.not_run_reason is None and state.debited and state.claimed


def test_support_preview_reserves_release_and_normalizes_budget_refusal(
    wp8_root: Path,  # noqa: F811
) -> None:
    from image_correction import wp8_live as module

    def mutate(raw: dict[str, Any]) -> None:
        raw["resources"]["cancel_release_timeout_seconds"] = 73.0

    write_settings(wp8_root, mutate)
    env = live(wp8_root)
    plan_unit(env.run, main_unit("C03"))
    advance_rows(env.run, env.ctx, env.inputs)
    request = load_review_request(env.run, C03, "fork")
    env.run.store.create_bytes(
        reviewer_file_path(C03, "fork"), json.dumps(packet_payload(request)).encode()
    )
    forked = run_fork_phase(env.run, env.ctx, env.inputs)["forked"]
    assert isinstance(forked, list) and C03 in forked
    resources = env.run.settings.resources
    assert resources.cancel_release_timeout_seconds == 73.0
    prior_phases = phase_names(env.run)
    old_bound = resources.operator_command_timeout_seconds + resources.resource_wait_timeout_seconds

    def require_budget(_run: object, bound: float, _now: object) -> None:
        assert bound == old_bound + resources.cancel_release_timeout_seconds
        raise BudgetRefusedError("test-only refused release headroom")

    with (
        patch.object(module, "_service_bound", return_value=0.0),
        patch.object(module, "require_budget", side_effect=require_budget) as budget,
        pytest.raises(InfrastructureStopError) as stopped,
    ):
        module.run_support_preview_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == RUNTIME_BUDGET_EXHAUSTED
    budget.assert_called_once()
    assert phase_names(env.run) == prior_phases


def test_decision_file_problems_leave_the_row_open(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    plan_unit(env.run, main_unit("C03"))
    advance_rows(env.run, env.ctx, env.inputs)
    request = load_review_request(env.run, C03, "fork")
    env.run.store.create_bytes(
        reviewer_file_path(C03, "fork"), json.dumps(packet_payload(request)).encode()
    )
    run_fork_phase(env.run, env.ctx, env.inputs)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {C03: "decision_absent"}
    from image_correction.wp8_live import run_support_preview_phase

    run_support_preview_phase(env.run, env.ctx, env.inputs)
    decision = load_review_request(env.run, C03, "decision")
    reseeded = {**decision_payload(decision), "editor_seed": 7}
    env.run.store.create_bytes(reviewer_file_path(C03, "decision"), json.dumps(reseeded).encode())
    before = phase_names(env.run)
    result: Any = run_execute_phase(env.run, env.ctx, env.inputs)
    assert result["executed"] == {} and result["invalid"][0]["row"] == C03
    assert result["invalid"][0]["reason_code"] == REVIEWER_PACKET_INVALID
    assert phase_names(env.run) == before and debit_for_row(env.run, C03) is None


def test_an_interrupted_debit_is_recorded_from_the_store_never_redispatched(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork = fork_row(env, C03)
    slot = env.run.slot(C03)
    persist_debit(
        env.run,
        slot=slot,
        job_id=fork.child_job_id,
        authorization_id=f"{fork.child_job_id}-authorization",
        profile_id=SDXL_PROFILE,
        now=NOW,
    )
    baseline_id, identity = sdxl_identity(env)
    claim_baseline(
        env.run,
        baseline_id,
        identity,
        route_id=SDXL,
        row_slug=C03,
        job_id=fork.child_job_id,
        now=NOW,
    )
    job = env.sim.jobs[fork.child_job_id]
    job.move("awaiting_candidate_review", None)
    for kind, media_type, data in env.sim.candidate_artifacts:
        env.sim.add_artifact(job.job_id, kind, media_type, data)
    result: Any = run_execute_phase(env.run, env.ctx, env.inputs)
    assert result == {
        "phase": "execute",
        "recovered": {C03: "candidate_pending_review"},
        "executed": {},
        "invalid": [],
    }
    assert env.sim.calls == [] and env.log == []
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.CANDIDATE_PENDING_REVIEW and len(row.artifacts) == 2
    status = load_baseline(env.run, baseline_id, identity)
    assert status.state == "unusable" and status.reason_code == CALIBRATION_INTERRUPTED

    env = live(wp8_root, "t2")
    fork = fork_row(env, C03)
    persist_debit(
        env.run,
        slot=env.run.slot(C03),
        job_id=fork.child_job_id,
        authorization_id=f"{fork.child_job_id}-authorization",
        profile_id=SDXL_PROFILE,
        now=NOW,
    )
    assert run_execute_phase(env.run, env.ctx, env.inputs)["recovered"] == {C03: "failed"}
    assert receipts(env.run, C03)[-1].reason_code == DISPATCH_INTERRUPTED


def test_execute_family_filter_and_phase_arguments(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    fork_row(env, C03)
    result: Any = run_live_phase(
        env.run, "execute", env.ctx, env.inputs, family=EditorFamily.FLUX2_KLEIN
    )
    assert result["executed"] == {} and env.sim.calls == []
    with pytest.raises(WP8EvaluationError, match="unknown live phase"):
        run_live_phase(env.run, "ground", env.ctx, env.inputs)
    with pytest.raises(WP8EvaluationError, match="family filter"):
        run_live_phase(env.run, "plan", env.ctx, env.inputs, family=EditorFamily.SDXL)


# Candidate review.


@pytest.mark.parametrize("problem", ["unreadable", "identity", "unsupported"])
def test_debit_recovery_settles_store_failure_and_unknown_code_once(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    env = live(wp8_root)
    fork = fork_row(env, C03)
    persist_debit(
        env.run,
        slot=env.run.slot(C03),
        job_id=fork.child_job_id,
        authorization_id="test-authorization",
        profile_id=SDXL_PROFILE,
        now=NOW,
    )
    env.sim.jobs[fork.child_job_id].move("failed", "openai_images_server_code_unsupported")
    original = env.sim.get_job

    def read(job_id: str) -> DurableCorrectionJob:
        if problem == "unreadable":
            raise OSError("test-owned recovery read failure")
        job = original(job_id)
        assert job is not None
        return dataclasses.replace(job, job_id="sibling") if problem == "identity" else job

    monkeypatch.setattr(env.sim, "get_job", read)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["recovered"] == {C03: "failed"}
    row = receipts(env.run, C03)[-1]
    expected = (
        "openai_images_server_code_unsupported"
        if problem == "unsupported"
        else DISPATCH_INTERRUPTED
    )
    assert row.reason_code == expected
    assert run_execute_phase(env.run, env.ctx, env.inputs)["recovered"] == {}
    assert not any("plan-review" in call for call in env.sim.calls)


@pytest.mark.parametrize("problem", ["final-store", "release-probe"])
def test_post_debit_probe_stop_writes_receipt_before_raise(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    env.log.clear()
    original = env.sim.get_job

    def read(job_id: str) -> DurableCorrectionJob | None:
        if env.log and env.log[-1].startswith("stop:"):
            raise OSError("test-owned final store read failure")
        return original(job_id)

    samples = 0

    def resource_sample() -> Any:
        nonlocal samples
        samples += 1
        if samples > 1:
            raise OSError("test-owned release probe failure")
        return sample(64)

    if problem == "final-store":
        monkeypatch.setattr(env.sim, "get_job", read)
    else:
        env.ctx = dataclasses.replace(env.ctx, resources=SimpleNamespace(sample=resource_sample))
    env.sim.telemetry = calibrating_telemetry()
    expected = JOB_STATUS_UNAVAILABLE if problem == "final-store" else RESOURCE_ADMISSION
    with pytest.raises(InfrastructureStopError, match=expected):
        run_execute_phase(env.run, env.ctx, env.inputs)
    row = receipts(env.run, C03)[-1]
    assert row.stage == "execute" and row.reason_code == expected
    assert row.outcome is Outcome.FAILED and row.generation_calls == 1
    calls = list(env.sim.calls)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {}
    assert env.sim.calls == calls


def pending_candidate(env: Live) -> Any:
    fork = fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: "candidate_pending_review"
    }
    env.log.clear()
    env.sim.calls.clear()
    return fork


def write_candidate_review(env: Live, decision: str, *, row: str = C03, **changes: object) -> None:
    request = load_review_request(env.run, row, "candidate")
    body = {
        "schema_version": "r2-wp8-candidate-review-v1",
        "run_id": env.run.run_id,
        "row_slug": row,
        "job_id": request["job_id"],
        "expected_etag": request["expected_etag"],
        "decision": decision,
        "reviewer_id": "test-reviewer",
        "reviewed_at": REVIEWER_TIME,
        "rationale": "test-owned review",
        **changes,
    }
    env.run.store.create_bytes(reviewer_file_path(row, "candidate"), json.dumps(body).encode())


def test_candidate_accept_runs_only_correction_serve_and_records_once(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork = pending_candidate(env)
    write_candidate_review(env, "accept")
    result: Any = run_live_phase(env.run, "candidate-review", env.ctx, env.inputs)
    assert result["reviewed"] == {C03: "review"}
    assert env.log == [
        "launch:correction-serve",
        "verify:correction-serve",
        "stop:correction-serve:60.0",
    ]
    assert f"POST /v1/correction/jobs/{fork.child_job_id}/candidate-review" in env.sim.calls
    row = receipts(env.run, C03)[-1]
    assert row.stage == "review" and row.outcome is Outcome.REVIEW
    assert row.reason_code == "evaluation_candidate_not_production_eligible"
    assert row.generation_calls == 1 and len(row.artifacts) == 2
    env.sim.calls.clear()
    assert run_candidate_review_phase(env.run, env.ctx, env.inputs)["reviewed"] == {}
    assert env.sim.calls == []


@pytest.mark.parametrize(
    "cause", ["coordinator-refusal", "stale-etag", "changed-job", "unexpected"]
)
def test_real_candidate_review_api_distinguishes_refusal_from_conflict(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    cause: str,
) -> None:
    """Real ASGI route, dispatcher and coordinator, with labelled in-memory storage."""
    from test_correction_jobs_api import api_limits
    from test_correction_runtime import composed_runtime

    from image_correction.correction_jobs_api import create_correction_jobs_app

    env = live(wp8_root)
    fork = pending_candidate(env)
    write_candidate_review(env, "accept")
    before_job = env.sim.get_job(fork.child_job_id)
    before_rows = receipts(env.run, C03)
    wire: list[tuple[int, dict[str, object]]] = []

    def coordinator_review(job_id: str, **kwargs: Any) -> DurableCorrectionJob:
        if cause == "unexpected":
            raise RuntimeError("test-owned unexpected coordinator failure")
        if cause == "stale-etag":
            env.sim.jobs[job_id].version += 1
        coordinator = SimpleNamespace(
            _store=SimpleNamespace(
                get_job=env.sim.get_job,
                candidates_for_job=lambda _: (),
            )
        )
        try:
            return candidate_coordinator.CandidateCoordinator.review_candidate(
                coordinator,
                job_id,
                **kwargs,
            )
        except candidate_coordinator.CandidateCoordinatorError:
            if cause == "changed-job":
                env.sim.jobs[job_id].move("needs_review", "changed_during_review")
            raise

    runtime = composed_runtime(wp8_root.parent)
    monkeypatch.setattr(runtime, "_store", env.sim)
    monkeypatch.setattr(runtime, "review_candidate", coordinator_review)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda *_: None,
        review_resolver=lambda *_: None,
        review_importer=lambda *_: ("unused", False),
        authorize_request=lambda _: "test-actor",
    )

    def refusal(job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        async def post() -> HttpResponse:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.post(
                    f"/v1/correction/jobs/{job.job_id}/candidate-review",
                    json=payload,
                )
                wire.append((response.status_code, response.json()))
                return env.sim._json(response.status_code, response.json())

        return asyncio.run(post())

    monkeypatch.setattr(env.sim, "_candidate_review", refusal)
    if cause == "coordinator-refusal":
        assert run_candidate_review_phase(env.run, env.ctx, env.inputs)["reviewed"] == {
            C03: "failed"
        }
        row = receipts(env.run, C03)[-1]
        assert row.stage == "review" and row.reason_code == REVIEW_REFUSED_REASON
        proof, _ = env.run.store.read_json(row.artifacts[-1].relative_path)
        assert proof == {
            "job_id": fork.child_job_id,
            "state": "awaiting_candidate_review",
            "etag": before_job.etag,
            "stored_reason_code": before_job.reason_code,
            "service_code": "candidate_review_invalid",
        }
        assert env.sim.get_job(fork.child_job_id) == before_job
        calls = list(env.sim.calls)
        assert run_candidate_review_phase(env.run, env.ctx, env.inputs)["reviewed"] == {}
        assert env.sim.calls == calls
    else:
        with pytest.raises(InfrastructureStopError, match=JOB_STATUS_UNAVAILABLE):
            run_candidate_review_phase(env.run, env.ctx, env.inputs)
        assert receipts(env.run, C03) == before_rows
    expected = (
        (409, "candidate_review_conflict")
        if cause == "stale-etag"
        else (500, "correction_internal_error")
        if cause == "unexpected"
        else (422, "candidate_review_invalid")
    )
    assert wire == [(expected[0], {"error": expected[1]})]


@pytest.mark.parametrize("cause", ["refused", "unexpected"])
def test_preview_api_distinguishes_named_refusal_from_unexpected_error(
    project_tmp: Path, cause: str
) -> None:
    """Real ASGI error mapping with labelled preview errors and no editor call."""
    from test_correction_jobs_api import api_limits
    from test_correction_runtime import composed_runtime

    from image_correction.correction_jobs_api import create_correction_jobs_app
    from image_correction.correction_review_operator import OperatorReviewError

    runtime = composed_runtime(project_tmp)

    def preview(_body: bytes, _actor: str, _job: str) -> dict[str, object]:
        if cause == "refused":
            raise OperatorReviewError("test-owned preview refusal")
        raise RuntimeError("test-owned unexpected preview failure")

    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda *_: None,
        review_resolver=lambda *_: None,
        review_importer=lambda *_: ("unused", False),
        authorize_request=lambda _: "test-actor",
        support_preview=preview,
    )

    async def post() -> None:
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.post(
                    "/v1/correction/jobs/test-job/support-preview", json={}
                )
                expected = (
                    (422, "support_preview_refused")
                    if cause == "refused"
                    else (500, "correction_internal_error")
                )
                assert (response.status_code, response.json()) == (
                    expected[0],
                    {"error": expected[1]},
                )
        finally:
            await runtime.close()

    asyncio.run(post())


@pytest.mark.parametrize(
    "change", ["missing", "identity", "state", "etag", "unreadable", "after-teardown"]
)
def test_review_422_requires_unchanged_durable_proof(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    env = live(wp8_root)
    fork = pending_candidate(env)
    write_candidate_review(env, "accept")
    original = env.sim.get_job
    reads = 0

    def refusal(job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        def read(job_id: str) -> DurableCorrectionJob | None:
            nonlocal reads
            reads += 1
            job = original(job_id)
            if change == "after-teardown" and reads == 1:
                return job
            if change == "missing":
                return None
            if change == "unreadable":
                raise OSError("test-owned read failure")
            assert job is not None
            return dataclasses.replace(
                job,
                job_id="sibling" if change == "identity" else job.job_id,
                state=CorrectionJobState.NEEDS_REVIEW if change == "state" else job.state,
                etag="f" * 64 if change in {"etag", "after-teardown"} else job.etag,
            )

        monkeypatch.setattr(env.sim, "get_job", read)
        return env.sim._json(422, {"error": "candidate_review_invalid"})

    monkeypatch.setattr(env.sim, "_candidate_review", refusal)
    with pytest.raises(InfrastructureStopError, match=JOB_STATUS_UNAVAILABLE):
        run_candidate_review_phase(env.run, env.ctx, env.inputs)
    assert receipts(env.run, C03)[-1].stage == "execute"
    assert original(fork.child_job_id).state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW


def test_review_refusal_continues_to_next_row(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = live(wp8_root)
    first = pending_candidate(env)
    next_row = slug("C06", SDXL)
    fork_row(env, next_row)
    env.sim.telemetry = calibrating_telemetry(2)
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        next_row: "candidate_pending_review",
    }
    write_candidate_review(env, "accept")
    write_candidate_review(env, "accept", row=next_row)
    original = env.sim._candidate_review

    def review(job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        if job.job_id == first.child_job_id:
            return env.sim._json(422, {"error": "candidate_review_invalid"})
        return original(job, payload)

    monkeypatch.setattr(env.sim, "_candidate_review", review)
    assert run_candidate_review_phase(env.run, env.ctx, env.inputs)["reviewed"] == {
        C03: "failed",
        next_row: "review",
    }
    assert receipts(env.run, C03)[-1].reason_code == REVIEW_REFUSED_REASON


@pytest.mark.parametrize("response", [503, 500, 422, 409, "transport"])
def test_candidate_review_unknown_protocol_and_transport_failures_stop(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    response: int | str,
) -> None:
    env = live(wp8_root)
    fork = pending_candidate(env)
    write_candidate_review(env, "accept")
    before = env.sim.get_job(fork.child_job_id)

    def refusal(job: SimJob, payload: dict[str, Any]) -> HttpResponse:
        if response == "transport":
            raise LoopbackTransportError("test-owned timeout")
        assert isinstance(response, int)
        return env.sim._json(response, {"error": "unknown_code"})

    monkeypatch.setattr(env.sim, "_candidate_review", refusal)
    with pytest.raises(InfrastructureStopError, match=JOB_STATUS_UNAVAILABLE):
        run_candidate_review_phase(env.run, env.ctx, env.inputs)
    assert env.sim.get_job(fork.child_job_id) == before
    assert receipts(env.run, C03)[-1].stage == "execute"


def test_candidate_reject_settles_without_generating(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    fork = pending_candidate(env)
    write_candidate_review(env, "reject")
    assert run_candidate_review_phase(env.run, env.ctx, env.inputs)["reviewed"] == {C03: "rejected"}
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.REJECTED and row.reason_code == CANDIDATE_REJECTED_BY_REVIEW
    assert env.sim.jobs[fork.child_job_id].state == "needs_review"
    assert not any("plan-review" in call for call in env.sim.calls)


def test_candidate_reject_that_would_generate_again_stops(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    pending_candidate(env)
    env.sim.reject_script = [("candidate_running", None)]
    write_candidate_review(env, "reject")
    with pytest.raises(InfrastructureStopError) as stopped:
        run_candidate_review_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == DURABLE_CANDIDATE_RESUME_PENDING
    assert receipts(env.run, C03)[-1].stage == "execute"


def test_candidate_review_file_must_bind_the_job_etag(wp8_root: Path) -> None:  # noqa: F811
    env = live(wp8_root)
    pending_candidate(env)
    write_candidate_review(env, "accept", expected_etag="d" * 64)
    result: Any = run_candidate_review_phase(env.run, env.ctx, env.inputs)
    assert result["reviewed"] == {} and result["invalid"][0]["row"] == C03
    assert env.sim.calls == [] and env.log == []
    assert receipts(env.run, C03)[-1].stage == "execute"


def test_non_default_live_bounds_reach_the_phases(wp8_root: Path) -> None:  # noqa: F811
    """Poll, stop and operator bounds and the review text bound come from the profile."""

    def mutate(raw: dict[str, Any]) -> None:
        raw["resources"].update(
            cooldown_seconds=12.0,
            progress_poll_interval_seconds=0.25,
            service_stop_timeout_seconds=7.0,
            operator_command_timeout_seconds=123.0,
        )
        raw["limits"]["max_review_text_characters"] = 16

    write_settings(wp8_root, mutate)
    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: "candidate_pending_review"
    }
    assert [kind for kind, _ in env.operator.calls] == ["fork", "support-preview", "register"]
    assert set(env.operator.timeouts) == {123.0}
    assert "stop:editor-serve:7.0" in env.log and "stop:correction-serve:7.0" in env.log
    assert 0.25 in env.clock.sleeps and 1.0 not in env.clock.sleeps
    assert env.clock.sleeps[-1] == 12.0 and 300.0 not in env.clock.sleeps
    # The 17-character rationale exceeds the configured 16-character bound.
    write_candidate_review(env, "accept")
    result: Any = run_candidate_review_phase(env.run, env.ctx, env.inputs)
    assert result["reviewed"] == {} and result["invalid"][0]["row"] == C03
    assert "rationale exceeds" in result["invalid"][0]["detail"]
    assert receipts(env.run, C03)[-1].stage == "execute"


def _telemetry_payload_bytes(snapshot: TelemetrySnapshot) -> int:
    return len(
        json.dumps(
            {
                "schema_version": TELEMETRY_SCHEMA,
                "workers": [dataclasses.asdict(worker) for worker in snapshot.workers],
            }
        ).encode()
    )


def test_non_default_telemetry_byte_limit_reaches_telemetry_and_execute(
    wp8_root: Path,  # noqa: F811
) -> None:
    idle_bytes = _telemetry_payload_bytes(snap(idle(0)))
    write_settings(
        wp8_root, lambda raw: raw["resources"].update(max_telemetry_bytes=idle_bytes - 1)
    )
    short = live(wp8_root, "t1")
    assert _telemetry(short.ctx, short.run, "http://127.0.0.1:8100") is None
    assert short.sim.telemetry_max_bytes == [idle_bytes - 1]
    fork_row(short, C03)
    short.sim.telemetry = calibrating_telemetry()
    with pytest.raises(InfrastructureStopError) as stopped:
        run_execute_phase(short.run, short.ctx, short.inputs)
    assert stopped.value.reason_code == STEP_TELEMETRY_UNAVAILABLE
    assert debit_for_row(short.run, C03) is None

    write_settings(wp8_root, lambda raw: raw["resources"].update(max_telemetry_bytes=idle_bytes))
    exact = live(wp8_root, "t2")
    assert _telemetry(exact.ctx, exact.run, "http://127.0.0.1:8100") == snap(idle(0))
    assert exact.sim.telemetry_max_bytes == [idle_bytes]

    calibrating = calibrating_telemetry()
    calib_bytes = max(
        _telemetry_payload_bytes(item)
        for item in calibrating
        if isinstance(item, TelemetrySnapshot)
    )
    write_settings(wp8_root, lambda raw: raw["resources"].update(max_telemetry_bytes=calib_bytes))
    env = live(wp8_root, "t3")
    fork_row(env, C03)
    env.sim.telemetry = calibrating
    assert run_execute_phase(env.run, env.ctx, env.inputs)["executed"] == {
        C03: "candidate_pending_review"
    }
    assert set(env.sim.telemetry_max_bytes) == {calib_bytes}


def test_an_already_applied_review_is_recorded_without_a_second_post(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork = pending_candidate(env)
    write_candidate_review(env, "reject")
    env.sim.jobs[fork.child_job_id].move("needs_review", CANDIDATE_ROUTES_EXHAUSTED)
    assert run_candidate_review_phase(env.run, env.ctx, env.inputs)["reviewed"] == {C03: "rejected"}
    assert env.sim.calls == [] and env.log == []

    env = live(wp8_root, "t2")
    fork = pending_candidate(env)
    write_candidate_review(env, "accept")
    env.sim.jobs[fork.child_job_id].move("candidate_running", None)
    with pytest.raises(InfrastructureStopError) as stopped:
        run_candidate_review_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == JOB_STATUS_UNAVAILABLE


# Outcome allowlists (decision 130 property tests).

_STATES = sorted(item.value for item in CorrectionJobState)
_REASONS = st.one_of(
    st.none(),
    st.sampled_from(
        [
            "planning_no_op",
            "candidate_accepted_by_review",
            CANDIDATE_REJECTED_BY_REVIEW,
            CANDIDATE_ROUTES_EXHAUSTED,
            "candidate_rejected_by_gate",
            "evaluation_candidate_not_production_eligible",
            "cancellation_acknowledged",
            "job_deadline_exceeded",
        ]
    ),
    st.text(max_size=12),
)
_FORBIDDEN = {Outcome.NOT_RUN, Outcome.NO_OP, Outcome.UNSUPPORTED, Outcome.PLAN_READY}


def durable(state: str, reason: str | None) -> DurableCorrectionJob:
    return Sim()._durable(SimJob("job-1", state, reason))


@PROPERTY
@given(
    state=st.sampled_from(_STATES),
    reason=_REASONS,
    dispatch=st.sampled_from([None, PLAN_REVIEW_DISPATCH_REFUSED, PLAN_REVIEW_DISPATCH_AMBIGUOUS]),
    trigger=st.sampled_from([None, "cancel_probe", "step_stall", "generation_deadline"]),
    escalated=st.booleans(),
    exited=st.booleans(),
    present=st.booleans(),
)
def test_candidate_outcome_passes_only_a_stable_mapped_store_state(
    state: str,
    reason: str | None,
    dispatch: str | None,
    trigger: Any,
    escalated: bool,
    exited: bool,
    present: bool,
) -> None:
    state_ = _Dispatch(
        debited=True,
        dispatch_reason=dispatch,
        trigger=trigger,
        escalated=escalated,
        exited=exited,
    )
    outcome, code = _candidate_outcome(state_, durable(state, reason) if present else None)
    assert outcome not in _FORBIDDEN
    assert code is None or _REASON_PATTERN.fullmatch(code)
    if outcome is not Outcome.FAILED:
        assert present and dispatch is None and state in CANDIDATE_STABLE_STATES
        assert trigger is None or state in TERMINAL_STATES
        assert not escalated or state in TERMINAL_STATES
        assert outcome is outcome_for_state(state, reason)


@PROPERTY
@given(
    decision=st.sampled_from(["accept", "reject"]),
    state=st.sampled_from(_STATES),
    reason=_REASONS,
)
def test_review_outcome_rejects_only_where_the_service_settles_a_rejection(
    decision: Any, state: str, reason: str | None
) -> None:
    outcome, code = _review_outcome(decision, durable(state, reason))
    assert outcome not in _FORBIDDEN
    if decision == "reject":
        settled = (state, reason) in {
            ("needs_review", CANDIDATE_ROUTES_EXHAUSTED),
            ("failed", CANDIDATE_REJECTED_BY_REVIEW),
        }
        expected = (
            (Outcome.REJECTED, CANDIDATE_REJECTED_BY_REVIEW)
            if settled
            else (Outcome.FAILED, UNMAPPED_JOB_STATE)
        )
        assert (outcome, code) == expected
    elif outcome is not Outcome.FAILED:
        try:
            assert outcome is outcome_for_state(state, reason)
        except WP8ContractError:  # pragma: no cover - an unmapped state never passes
            pytest.fail("an unmapped accepted state passed")


def test_review_reasons_match_the_candidate_coordinator() -> None:
    source = inspect.getsource(candidate_coordinator)
    for code in (CANDIDATE_REJECTED_BY_REVIEW, CANDIDATE_ROUTES_EXHAUSTED):
        assert f'reason_code="{code}"' in source


# Grounding gate and baseline import.


def test_ground_phase_records_the_blocked_gate_once_and_closes_continuations(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    inputs = load_live_inputs(run, require_verified_fixtures=False)
    ids = placement_case_ids(run, inputs)
    assert ids
    with pytest.raises(WP8EvaluationError, match="before the grounding gate"):
        run_ground_phase(run, inputs)
    for case_id in ids:
        plan_unit(
            run,
            main_unit(case_id),
            state="needs_review",
            reason="placement_review_required",
            bundle=None,
            audit_plan=None,
            reason_codes=(wp8_grounding.PLACEMENT_NOT_PERMITTED,),
        )
    expected = [
        slot.key.slug
        for slot in run.slots
        if slot.key.experiment_stratum is Stratum.PLACEMENT
        and not is_zero_call(slot)
        and not receipts(run, slot.key.slug)
    ]
    result: Any = run_ground_phase(run, inputs)
    assert result["status"] == "not_passed" and result["reason_code"] == C2_BLOCKED_REASON
    assert result["closed_rows"] == expected
    for row in expected:
        assert receipts(run, row)[-1].reason_code == C2_BLOCKED_REASON
    record = load_ground_record(run)
    assert record is not None and record["approved_scope_enabled"] is False
    assert [item["case_id"] for item in record["cases"]] == list(ids)
    with pytest.raises(WP8EvaluationError, match="already recorded"):
        run_ground_phase(run, inputs)


async def test_accepted_ground_phase_reads_real_v08_evidence_and_closes_continuations(
    wp8_root: Path,  # noqa: F811
) -> None:
    write_settings(wp8_root, blocked_c2=False)
    # Decision 638: the accepted V09 is stale on the V10 code (cbebd5be), so the freeze refuses
    # it before any run root exists. The accepted ground phase needs re-qualification on the
    # running revision (a live GPU run, not_run), never a profile that claims V10 unqualified.
    assert wp8_grounding.c2_code_revision() != wp8_grounding.ACCEPTED_PLACEMENT_REVISION
    with pytest.raises(
        WP8EvaluationError, match=r"^the accepted C2 revision is not the running code's revision$"
    ):
        prepare(wp8_root)
    assert not (wp8_root / "runs").exists()


@pytest.mark.parametrize(
    "problem", ["unknown-placement-code", "malformed-annotation", "malformed-visual"]
)
def test_invalid_grounding_inputs_stop_the_gate_without_a_record(
    wp8_root: Path,  # noqa: F811
    problem: str,
) -> None:
    run = prepare(wp8_root)
    inputs = load_live_inputs(run, require_verified_fixtures=False)
    ids = placement_case_ids(run, inputs)
    for case_id in ids:
        codes = ("placement_test_unknown",) if problem == "unknown-placement-code" else ()
        plan_unit(run, main_unit(case_id), bundle=None, audit_plan=None, reason_codes=codes)
    if problem == "malformed-annotation":
        run.store.create_bytes(grounding_file_path(ids[0], "annotation"), b"{}")
    if problem == "malformed-visual":
        run.store.create_bytes(grounding_file_path(ids[0], "visual"), b"[]")
    with pytest.raises(WP8EvaluationError, match="grounding input is invalid"):
        run_ground_phase(run, inputs)
    assert load_ground_record(run) is None


def test_baseline_import_binds_the_route_identity_and_refuses_incomplete_values(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    baseline_id, identity = sdxl_identity(env)
    body = baseline_import_document(env, first_step_seconds=2.0)
    for change, message in (
        ({"identity_sha256": "c" * 64}, "another route timing identity"),
        ({"run_id": "other"}, "another schema or run"),
        ({"source_report_sha256": "x"}, "source report digest"),
        ({"source_report_path": "runs/missing.json"}, "missing or outside"),
        ({"source_report_sha256": "1" * 64}, "digest differs"),
        ({"extra": 1}, "fields differ"),
    ):
        with pytest.raises(WP8EvaluationError, match=message):
            import_step_baseline(env.run, env.ctx, json.dumps({**body, **change}).encode(), now=NOW)
    with pytest.raises(WP8EvaluationError, match="strict bounded JSON"):
        import_step_baseline(env.run, env.ctx, b"{", now=NOW)
    assert load_baseline(env.run, baseline_id, identity).state == "absent"
    data = json.dumps(body).encode()
    settings = env.run.settings
    cap = settings.limits.model_copy(update={"max_baseline_import_bytes": len(data) - 1})
    bounded = dataclasses.replace(env.run, settings=settings.model_copy(update={"limits": cap}))
    with pytest.raises(WP8EvaluationError, match="strict bounded JSON"):
        import_step_baseline(bounded, env.ctx, data, now=NOW)
    cap = cap.model_copy(update={"max_baseline_import_bytes": len(data)})
    bounded = dataclasses.replace(env.run, settings=settings.model_copy(update={"limits": cap}))
    import_step_baseline(bounded, env.ctx, data, now=NOW)
    status = load_baseline(env.run, baseline_id, identity)
    assert status.state == "frozen" and status.baseline is not None
    assert status.baseline.first_step_seconds == 2.0
    with pytest.raises(WP8EvaluationError, match="already claimed or frozen"):
        import_step_baseline(env.run, env.ctx, json.dumps(body).encode(), now=NOW)


def assert_sealed_baseline_missing(env: Live, row_slug: str) -> None:
    from image_correction.wp8_evaluation import seal_run

    sealed = seal_run(env.run, now=NOW)
    manifest, _ = env.run.store.read_json(sealed.relative_path)
    row = next(row for row in manifest["rows"] if row["slug"] == row_slug)
    assert row["final_outcome"] == "not_run"
    assert row["final_reason_code"] == STEP_BASELINE_MISSING


@pytest.mark.parametrize(
    "field,value",
    [
        ("tail_seconds", None),
        ("steps_completed", 2),
        ("generation_seconds", 901.0),
        ("triggered", True),
    ],
)
def test_recovered_baseline_revalidates_source_after_recovery(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: object,
) -> None:
    import image_correction.wp8_live as module

    env = live(wp8_root)
    fork_row(env, C03)
    env.sim.telemetry = calibrating_telemetry()
    with monkeypatch.context() as patch:
        patch.setattr(module, "_calibration_result", lambda *args, **kwargs: None)
        run_execute_phase(env.run, env.ctx, env.inputs)
    route = env.run.settings.route(SDXL)
    facts = env.ctx.facts(env.run.profile(SDXL_PROFILE))
    module._recover_calibration(env.run, route, facts, now=NOW)
    baseline_id, identity = sdxl_identity(env)
    assert load_baseline(env.run, baseline_id, identity).state == "frozen"
    path, _, _ = module.load_receipts(env.run.store, C03)[-1]
    row, _ = env.run.store.read_json(path)
    row["watchdog"][field] = value
    if field == "triggered":
        row["watchdog"]["trigger_reason"] = "generation_deadline"
    env.run.store.path(path).write_bytes(module.canonical_json(row))
    # Also rehash the binding: the semantic validity check must independently hold.
    recovered_path = f"baselines/{baseline_id}--recovered.json"
    recovered, _ = env.run.store.read_json(recovered_path)
    recovered["source_report_sha256"] = env.run.store.read_json(path)[1]
    env.run.store.path(recovered_path).write_bytes(module.canonical_json(recovered))
    with pytest.raises(WP8EvaluationError, match="timing differs"):
        load_baseline(env.run, baseline_id, identity)


def test_owned_cleanup_unverified_marks_completed_calibration_interrupted(
    wp8_root: Path,  # noqa: F811
) -> None:
    import image_correction.wp8_live as module

    env = live(wp8_root)
    fork = fork_row(env, C03)
    baseline_id, identity = sdxl_identity(env)
    claim_baseline(
        env.run,
        baseline_id,
        identity,
        route_id=SDXL,
        row_slug=C03,
        job_id=fork.child_job_id,
        now=NOW,
    )
    worker = calibrating_telemetry()[-1].workers[0]
    assert worker.completed
    state = module._Dispatch(
        claimed=True,
        watchdog=SimpleNamespace(last=worker),
        stop=InfrastructureStopError(OWNED_CLEANUP_UNVERIFIED, "labelled cleanup failure"),
    )
    module._calibration_result(
        env.run,
        (baseline_id, identity),
        route=env.run.settings.route(SDXL),
        slot=env.run.slot(C03),
        job_id=fork.child_job_id,
        state=state,
        outcome=Outcome.CANDIDATE_PENDING_REVIEW,
        now=NOW,
    )
    status = load_baseline(env.run, baseline_id, identity)
    assert status.state == "unusable" and status.reason_code == CALIBRATION_INTERRUPTED


def test_pending_calibration_stays_open_with_truthful_seal(
    wp8_root: Path,  # noqa: F811
) -> None:
    from image_correction.wp8_evaluation import row_is_open

    env = live(wp8_root)
    first = fork_row(env, C03)
    persist_debit(
        env.run,
        slot=env.run.slot(C03),
        job_id=first.child_job_id,
        authorization_id=f"{first.child_job_id}-authorization",
        profile_id=SDXL_PROFILE,
        now=NOW,
    )
    baseline_id, identity = sdxl_identity(env)
    claim_baseline(
        env.run,
        baseline_id,
        identity,
        route_id=SDXL,
        row_slug=C03,
        job_id=first.child_job_id,
        now=NOW,
    )
    next_row = slug("C06", SDXL)
    fork_row(env, next_row)
    # Direct boundary: the claimed row has not yet received terminal telemetry.
    import image_correction.wp8_live as module

    fork = load_fork_record(env.run, next_row)
    assert fork is not None
    plan_row = receipts(env.run, next_row)[-1]
    with pytest.raises(WP8EvaluationError, match="cannot move to stage plan"):
        module.append_receipt(
            env.run,
            plan_row.model_copy(
                update={"reason_code": STEP_BASELINE_MISSING, "profile_sha256": "0" * 64}
            ),
        )
    assert (
        module._execute_row(env.run, env.ctx, env.inputs, env.run.slot(next_row), plan_row, fork)
        == STEP_BASELINE_MISSING
    )
    assert row_is_open(env.run.slot(next_row), receipts(env.run, next_row)[-1])
    assert debit_for_row(env.run, next_row) is None
    module._recover_debited(env.run, env.ctx, env.run.slot(C03), receipts(env.run, C03)[-1], first)
    assert_sealed_baseline_missing(env, next_row)


# Decision 636 residency cap at the four heavy call sites (example cap 1).


def hold_residue(env: Live, *, same_directory: bool = False) -> None:
    """A test-owned unverified residue on GPU 0 of this process (D6: sessions add).

    ``same_directory`` puts it in the fixture routes' own lease directory (FC-3.3).
    """

    domain = "test-other-domain"
    if same_directory:
        units = env.ctx.facts(env.run.profile(SDXL_PROFILE)).residency_units
        (domain,) = {item.domain for found in units.values() for item in found}
    residue = ResidencyUnit("test-owned-residue", domain, frozenset({0}))
    env.ctx.residency.reserve([(residue,)], 10)


@pytest.mark.parametrize("same_directory", [True, False], ids=["same-gpu-dir", "other-dir"])
def test_execute_at_the_residency_cap_closes_the_row_not_run_before_any_launch(
    wp8_root: Path,  # noqa: F811
    same_directory: bool,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    # Every earlier owned session released its verified reservations.
    assert env.ctx.residency.reservation_count() == 0
    hold_residue(env, same_directory=same_directory)
    env.log.clear()
    begun = phase_names(env.run).count("job-begin")
    with pytest.raises(InfrastructureStopError) as refused:
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert refused.value.reason_code == RESIDENCY_CAP_EXCEEDED
    row = receipts(env.run, C03)[-1]
    assert row.outcome is Outcome.NOT_RUN and row.reason_code == RESIDENCY_CAP_EXCEEDED
    assert env.log == [] and debit_for_row(env.run, C03) is None
    assert phase_names(env.run).count("job-begin") == begun
    assert env.ctx.residency.reservation_count() == 1


def test_plan_at_the_residency_cap_stops_before_the_job_and_any_launch(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    preplan_except(env, "C03")
    hold_residue(env)
    with pytest.raises(InfrastructureStopError) as refused:
        run_plan_phase(env.run, env.ctx, env.inputs)
    assert refused.value.reason_code == RESIDENCY_CAP_EXCEEDED
    assert env.log == [] and "job-begin" not in phase_names(env.run)
    assert load_unit_plan(env.run, main_unit("C03")) is None
    assert env.ctx.residency.reservation_count() == 1


def test_candidate_review_at_the_residency_cap_stops_before_the_job(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    pending_candidate(env)
    write_candidate_review(env, "accept")
    hold_residue(env)
    env.log.clear()
    before = receipts(env.run, C03)
    begun = phase_names(env.run).count("job-begin")
    with pytest.raises(InfrastructureStopError) as refused:
        run_candidate_review_phase(env.run, env.ctx, env.inputs)
    assert refused.value.reason_code == RESIDENCY_CAP_EXCEEDED
    assert env.log == [] and receipts(env.run, C03) == before
    assert phase_names(env.run).count("job-begin") == begun


def test_an_unverified_plan_cleanup_keeps_its_reservation(
    wp8_root: Path,  # noqa: F811
) -> None:
    log: list[str] = []
    stuck = Child("correction-serve", log)
    stuck.stop_result = False
    env = live(wp8_root, launcher=Launcher(log, **{"correction-serve": stuck}))
    preplan_except(env, "C08")
    with pytest.raises(InfrastructureStopError) as stopped:
        run_plan_phase(env.run, env.ctx, env.inputs)
    assert stopped.value.reason_code == OWNED_CLEANUP_UNVERIFIED
    # The SAM tree stopped verified; the stuck correction tree stays counted.
    assert [item.owner for item in env.ctx.residency.held_units()] == ["correction-serve#0"]
