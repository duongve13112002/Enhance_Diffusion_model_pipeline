"""Qwen-first C01-C14 evaluation with bounded suite-level service ownership."""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import AbstractContextManager
from dataclasses import replace
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Protocol, Self
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from image_correction.audit_plan import AuditPlan, Recommendation, SourceKind
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.evaluation_cases import (
    EXPECTED_CASE_IDS,
    MAX_LIVE_IMAGE_BYTES,
    AssetRecord,
    EvaluationCase,
    EvaluationSuite,
    ExpectedRoute,
    PromptRecord,
    SelectionExpectation,
    build_audit_invocation,
    load_evaluation_suite,
)
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.orchestration import ArtifactKind, ArtifactRecord, ArtifactRegistry
from image_correction.paths import ProjectPaths, resolve_project_path, resolve_project_root
from image_correction.qwen_client import (
    LocalImageAttachment,
    QwenClient,
    QwenClientConfig,
    qwen_client_config_from_settings,
    validate_loopback_base_url,
    vlm_evidence_sink_from_settings,
)
from image_correction.qwen_service import QwenSupervisorPool, managed_qwen_supervisor_pool
from image_correction.references import ReferenceRole
from image_correction.vlm_evidence import VlmCompletionEvidenceSink
from image_correction.vlm_prompts import VlmPromptRenderer

EVALUATION_RUNNER_VERSION: Literal["sprint4-evaluation-1"] = "sprint4-evaluation-1"
MAX_RECORD_BYTES = 1_048_576
MAX_BUNDLE_BYTES = 8_388_608
MAX_RAW_RESPONSE_ARTIFACT_BYTES = 16_777_216
MAX_EVALUATION_CONCURRENCY: Literal[2] = 2


class EvaluationOutputModel(BaseModel):
    """Immutable bounded output records that reject undocumented fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True, strict=True)


class EvaluationCaseStatus(StrEnum):
    COMPLETED = "completed"
    QWEN_FAILED = "qwen_failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class ExpectationMismatchCode(StrEnum):
    KIND = "kind_mismatch"
    STATUS = "status_mismatch"
    OBSERVATION = "observation_mismatch"
    AMBIGUOUS = "ambiguous_match"


class ExpectationMismatch(EvaluationOutputModel):
    expectation_id: str = Field(min_length=1, max_length=128)
    codes: Annotated[tuple[ExpectationMismatchCode, ...], Field(min_length=1, max_length=4)]
    plan_requirement_ids: Annotated[tuple[str, ...], Field(max_length=64)] = ()


class RawAttemptArtifact(EvaluationOutputModel):
    artifact_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1, max_length=512)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class EvaluationCaseRecord(EvaluationOutputModel):
    schema_version: Literal["0.1"] = "0.1"
    runner_version: Literal["sprint4-evaluation-1"] = EVALUATION_RUNNER_VERSION
    run_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
    suite_id: Literal["sprint4-c01-c14"]
    case_id: str = Field(pattern=r"^C(?:0[1-9]|1[0-4])$")
    input_binding_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reference_sha256s: tuple[str, ...]
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: EvaluationCaseStatus
    qwen_response_received: StrictBool
    qwen_attempt_count: int = Field(ge=0, le=2)
    qwen_repaired: StrictBool
    qwen_failure_code: str | None = Field(default=None, min_length=1, max_length=128)
    schema_valid: StrictBool
    semantic_coverage_valid: StrictBool
    route_safe: StrictBool
    expected_route: ExpectedRoute
    plan_recommendation: Recommendation | None = None
    plan_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    missing_expectation_ids: Annotated[tuple[str, ...], Field(max_length=64)] = ()
    mismatched_expectations: Annotated[tuple[ExpectationMismatch, ...], Field(max_length=64)] = ()
    raw_attempt_artifacts: Annotated[tuple[RawAttemptArtifact, ...], Field(max_length=2)] = ()
    needs_luna_simulation: StrictBool

    @model_validator(mode="after")
    def outcome_is_consistent(self) -> Self:
        if self.qwen_response_received != bool(self.qwen_attempt_count):
            raise ValueError("Qwen response flag must match the attempt count")
        if self.qwen_repaired != (self.qwen_attempt_count == 2):
            raise ValueError("Qwen repair flag must identify exactly two attempts")
        has_plan = self.plan_sha256 is not None
        if self.schema_valid != has_plan or has_plan != (self.plan_recommendation is not None):
            raise ValueError("schema-valid evaluation records require one validated plan identity")
        coverage = not self.missing_expectation_ids and not self.mismatched_expectations
        if self.semantic_coverage_valid != coverage:
            raise ValueError("semantic coverage does not match expectation findings")
        requires_luna = not self.schema_valid or not coverage or not self.route_safe
        if self.needs_luna_simulation != requires_luna:
            raise ValueError("Luna eligibility must follow only bounded Qwen failure conditions")
        if self.status is EvaluationCaseStatus.COMPLETED:
            if not self.schema_valid or self.qwen_failure_code is not None:
                raise ValueError("completed evaluation requires a valid Qwen plan")
        elif self.qwen_failure_code is None or self.schema_valid:
            raise ValueError("non-completed evaluation requires a bounded failure code")
        return self


class LunaReferenceInput(EvaluationOutputModel):
    """Reference identity and role without hidden evaluation labels."""

    asset: AssetRecord
    role: ReferenceRole
    requirement_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=64)]


class LunaCaseInput(EvaluationOutputModel):
    """The same upstream evidence shown to Qwen, excluding answer keys."""

    case_id: str = Field(pattern=r"^C(?:0[1-9]|1[0-4])$")
    title: str = Field(min_length=1, max_length=256)
    prompt: PromptRecord
    source: AssetRecord
    references: Annotated[tuple[LunaReferenceInput, ...], Field(max_length=16)] = ()
    selection: SelectionExpectation | None = None
    policy: CorrectionPolicy


class LunaQwenEvidence(EvaluationOutputModel):
    """Exhausted Qwen attempt provenance without evaluation answers."""

    case_id: str = Field(pattern=r"^C(?:0[1-9]|1[0-4])$")
    status: EvaluationCaseStatus
    qwen_response_received: StrictBool
    qwen_attempt_count: int = Field(ge=0, le=2)
    qwen_repaired: StrictBool
    qwen_failure_code: str | None = Field(default=None, min_length=1, max_length=128)
    raw_attempt_artifacts: Annotated[tuple[RawAttemptArtifact, ...], Field(max_length=2)] = ()
    needs_luna_simulation: Literal[True] = True


class LunaCaseExport(EvaluationOutputModel):
    input: LunaCaseInput
    original_prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_sha256s: Annotated[tuple[str, ...], Field(min_length=1, max_length=17)]
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    qwen_evidence: LunaQwenEvidence


class LunaEvaluationBundle(EvaluationOutputModel):
    schema_version: Literal["0.1"] = "0.1"
    bundle_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=128)
    label: Literal["non_production_luna_agent_simulation"] = "non_production_luna_agent_simulation"
    target_provider: Literal["codex"] = "codex"
    target_model: Literal["gpt-5.6-luna"] = "gpt-5.6-luna"
    persistent_agent_recommended: Literal[True] = True
    runtime_service: Literal[False] = False
    requires_explicit_review: Literal[True] = True
    import_policy: Literal["reviewed_replay_only"] = "reviewed_replay_only"
    prompt_revision: Literal["V06"] = "V06"
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    cases: Annotated[tuple[LunaCaseExport, ...], Field(min_length=1, max_length=14)]


class Sprint4EvaluationResult(EvaluationOutputModel):
    suite_id: Literal["sprint4-c01-c14"]
    run_id: str = Field(min_length=1, max_length=128)
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    records: Annotated[tuple[EvaluationCaseRecord, ...], Field(min_length=14, max_length=14)]
    resumed_case_ids: Annotated[tuple[str, ...], Field(max_length=14)] = ()
    record_paths: Annotated[tuple[str, ...], Field(min_length=14, max_length=14)]
    luna_bundle_path: str | None = Field(default=None, min_length=1, max_length=512)

    @model_validator(mode="after")
    def matrix_is_complete(self) -> Self:
        if tuple(record.case_id for record in self.records) != EXPECTED_CASE_IDS:
            raise ValueError("evaluation result must preserve ordered C01-C14")
        if len(set(self.resumed_case_ids)) != len(self.resumed_case_ids):
            raise ValueError("resumed case IDs must be unique")
        return self


class QwenServiceEndpoint(Protocol):
    """The selected managed pool lease exposes its exact replica endpoint."""

    @property
    def base_url(self) -> str: ...


class SuiteAuditCallable(Protocol):
    """Run one audit against the service yielded by the suite-level lease."""

    def __call__(
        self, invocation: AuditInvocation, service: QwenServiceEndpoint
    ) -> AuditExecution: ...


ServiceContextFactory = Callable[[], AbstractContextManager[QwenServiceEndpoint]]
CancellationProbe = Callable[[], bool]
InputStager = Callable[[Path, list[EvaluationCase]], Mapping[str, Path]]


class _ManagedSuiteAudit:
    """Bind each request client to the exact supervisor chosen by the pool lease."""

    def __init__(
        self,
        *,
        paths: ProjectPaths,
        renderer: VlmPromptRenderer,
        client_config: QwenClientConfig,
        evidence_sink: VlmCompletionEvidenceSink,
    ) -> None:
        self._paths = paths
        self._renderer = renderer
        self._client_config = client_config
        self._evidence_sink = evidence_sink

    def __call__(
        self,
        invocation: AuditInvocation,
        service: QwenServiceEndpoint,
    ) -> AuditExecution:
        client_config = replace(self._client_config, base_url=service.base_url)
        audit = QwenAuditService(
            paths=self._paths,
            renderer=self._renderer,
            client_context=lambda: QwenClient(
                project_root=self._paths.root,
                config=client_config,
                evidence_sink=self._evidence_sink,
            ),
            # Sprint 4 replays the full-plan protocol recorded in its evidence.
            protocol="full_audit_plan_v06",
            artifact_registry=ArtifactRegistry(),
        )
        return audit.audit(invocation)


def managed_sprint4_evaluation_runner(
    resolved: object,
    *,
    run_id: str,
    pool: QwenSupervisorPool | None = None,
    renderer: VlmPromptRenderer | None = None,
) -> Sprint4EvaluationRunner:
    """Assemble the runner around one actual managed pool lease and its selected endpoint."""

    from image_correction.config import runtime_settings_identity_payload

    vision = resolved.settings.require_vision()  # type: ignore[attr-defined]
    if vision.deployment_mode != "managed_local":
        raise ValueError("Sprint 4 managed evaluation requires managed-local Qwen")
    paths = resolved.project_paths  # type: ignore[attr-defined]
    selected_pool = pool or managed_qwen_supervisor_pool(resolved)
    selected_renderer = renderer or VlmPromptRenderer(paths.root)
    config_sha256 = _json_sha256(
        {
            "runner_version": EVALUATION_RUNNER_VERSION,
            "runtime_settings": (
                runtime_settings_identity_payload(resolved.settings)  # type: ignore[attr-defined]
            ),
            "prompt_templates": _prompt_template_hashes(paths.root),
        }
    )
    return Sprint4EvaluationRunner(
        project_root=paths.root,
        run_id=run_id,
        config_sha256=config_sha256,
        service_context=selected_pool.lease,
        audit_case=_ManagedSuiteAudit(
            paths=paths,
            renderer=selected_renderer,
            client_config=qwen_client_config_from_settings(
                resolved,  # type: ignore[arg-type]
                stage="audit",
            ),
            evidence_sink=vlm_evidence_sink_from_settings(resolved),  # type: ignore[arg-type]
        ),
    )


class Sprint4EvaluationRunner:
    """Evaluate the strict-live suite with one service lease and two Qwen calls in flight."""

    def __init__(
        self,
        *,
        project_root: str | Path,
        run_id: str,
        config_sha256: str,
        service_context: ServiceContextFactory,
        audit_case: SuiteAuditCallable,
        manifest_path: str | Path = "configs/evaluation/sprint4-cases.yaml",
        input_stager: InputStager | None = None,
    ) -> None:
        self._root = resolve_project_root(project_root)
        if not _valid_run_id(run_id):
            raise ValueError("evaluation run ID is invalid")
        if not _valid_sha256(config_sha256):
            raise ValueError("evaluation config hash is invalid")
        if not callable(service_context) or not callable(audit_case):
            raise TypeError("evaluation service and audit callables are required")
        self._run_id = run_id
        self._config_sha256 = config_sha256
        self._service_context = service_context
        self._audit_case = audit_case
        self._manifest_path = manifest_path
        self._input_stager = input_stager or _stage_evaluation_inputs
        self._records_directory: Path | None = None
        self._luna_directory: Path | None = None
        self._staged_input_paths: dict[str, Path] = {}

    def run(
        self,
        *,
        resume: bool = True,
        deadline_monotonic: float | None = None,
        cancellation_requested: CancellationProbe | None = None,
    ) -> Sprint4EvaluationResult:
        """Run all C01-C14 cases; this method never calls or simulates Luna."""

        if type(resume) is not bool:
            raise TypeError("resume must be a boolean")
        if deadline_monotonic is not None and (
            isinstance(deadline_monotonic, bool)
            or not isinstance(deadline_monotonic, (int, float))
            or not math.isfinite(deadline_monotonic)
        ):
            raise ValueError("evaluation deadline is invalid")
        cancelled = cancellation_requested or (lambda: False)
        if not callable(cancelled):
            raise TypeError("cancellation probe must be callable")
        suite = load_evaluation_suite(
            self._root,
            self._manifest_path,
            strict_live=True,
        )
        if any(
            case.policy.max_extra_vlm_calls != suite.planner_boundary.max_schema_repair_calls
            for case in suite.cases
        ):
            raise ValueError("evaluation suite must allow exactly one Qwen schema repair")
        self._ensure_output_directories()
        records: dict[str, EvaluationCaseRecord] = {}
        paths: dict[str, str] = {}
        resumed: list[str] = []
        pending: list[EvaluationCase] = []
        for case in suite.cases:
            binding = _case_binding(case, self._config_sha256)
            path = self._record_path(case.case_id, binding)
            paths[case.case_id] = path.relative_to(self._root).as_posix()
            if resume and path.is_file():
                record = _read_record(path)
                if (
                    record.run_id != self._run_id
                    or record.case_id != case.case_id
                    or record.input_binding_sha256 != binding
                    or record.config_sha256 != self._config_sha256
                    or record.original_prompt_sha256 != _text_sha256(case.prompt.original_prompt)
                    or record.source_sha256 != case.source.sha256
                    or record.reference_sha256s
                    != tuple(item.asset.sha256 for item in case.references)
                    or record.expected_route is not case.expected_route
                ):
                    raise ValueError("evaluation resume record has stale trusted bindings")
                self._validate_resumed_artifacts(record.raw_attempt_artifacts)
                records[case.case_id] = record
                resumed.append(case.case_id)
            elif path.exists():
                raise ValueError("evaluation run record already exists; resume or use a new run ID")
            else:
                pending.append(case)

        if pending:
            if cancelled():
                for case in pending:
                    records[case.case_id] = self._persist_failure(
                        case, EvaluationCaseStatus.CANCELLED, "cancelled"
                    )
            elif _expired(deadline_monotonic):
                for case in pending:
                    records[case.case_id] = self._persist_failure(
                        case, EvaluationCaseStatus.TIMED_OUT, "deadline_exceeded"
                    )
            else:
                self._staged_input_paths = dict(self._input_stager(self._root, pending))
                service_context = self._service_context()
                try:
                    service = service_context.__enter__()
                except Exception:
                    for case in pending:
                        records[case.case_id] = self._persist_failure(
                            case,
                            EvaluationCaseStatus.QWEN_FAILED,
                            "service_unavailable",
                        )
                else:
                    try:
                        validate_loopback_base_url(service.base_url)
                        with ThreadPoolExecutor(
                            max_workers=MAX_EVALUATION_CONCURRENCY,
                            thread_name_prefix="sprint4-qwen-eval",
                        ) as executor:
                            futures = {
                                executor.submit(
                                    self._evaluate_case,
                                    case,
                                    service,
                                    deadline_monotonic,
                                    cancelled,
                                ): case
                                for case in pending
                            }
                            for future in as_completed(futures):
                                case = futures[future]
                                records[case.case_id] = future.result()
                    except BaseException as error:
                        service_context.__exit__(type(error), error, error.__traceback__)
                        raise
                    else:
                        service_context.__exit__(None, None, None)

        ordered = tuple(records[case_id] for case_id in EXPECTED_CASE_IDS)
        bundle_path = self._write_luna_bundle(suite, ordered)
        return Sprint4EvaluationResult(
            suite_id=suite.suite_id,
            run_id=self._run_id,
            config_sha256=self._config_sha256,
            records=ordered,
            resumed_case_ids=tuple(resumed),
            record_paths=tuple(paths[case_id] for case_id in EXPECTED_CASE_IDS),
            luna_bundle_path=bundle_path,
        )

    def _evaluate_case(
        self,
        case: EvaluationCase,
        service: QwenServiceEndpoint,
        deadline: float | None,
        cancelled: CancellationProbe,
    ) -> EvaluationCaseRecord:
        if cancelled():
            return self._persist_failure(case, EvaluationCaseStatus.CANCELLED, "cancelled")
        if _expired(deadline):
            return self._persist_failure(case, EvaluationCaseStatus.TIMED_OUT, "deadline_exceeded")
        invocation = _bind_staged_inputs(
            build_audit_invocation(self._root, case),
            self._staged_input_paths,
        )
        try:
            execution = self._audit_case(invocation, service)
        except AuditExecutionError as error:
            return self._persist_failure(
                case,
                EvaluationCaseStatus.QWEN_FAILED,
                error.code,
                artifacts=error.artifacts,
                owner_request_id=invocation.request.request_id,
            )
        except Exception:
            return self._persist_failure(
                case, EvaluationCaseStatus.QWEN_FAILED, "audit_call_failed"
            )
        artifacts = self._validated_artifacts(
            execution.raw_response_artifacts,
            invocation.request.request_id,
        )
        if not 1 <= len(artifacts) <= 2 or execution.repaired != (len(artifacts) == 2):
            return self._persist_failure(
                case,
                EvaluationCaseStatus.QWEN_FAILED,
                "qwen_attempt_evidence_invalid",
                artifacts=execution.raw_response_artifacts[:2],
                owner_request_id=invocation.request.request_id,
            )
        if cancelled():
            return self._persist_failure(
                case,
                EvaluationCaseStatus.CANCELLED,
                "cancelled",
                artifacts=execution.raw_response_artifacts,
                owner_request_id=invocation.request.request_id,
            )
        if _expired(deadline):
            return self._persist_failure(
                case,
                EvaluationCaseStatus.TIMED_OUT,
                "deadline_exceeded",
                artifacts=execution.raw_response_artifacts,
                owner_request_id=invocation.request.request_id,
            )
        missing, mismatched = score_expectation_ledger(case, execution.plan)
        route_safe = _route_is_safe(case.expected_route, execution.plan.recommendation)
        record = self._base_record(
            case,
            status=EvaluationCaseStatus.COMPLETED,
            qwen_attempt_count=len(artifacts),
            qwen_failure_code=None,
            schema_valid=True,
            route_safe=route_safe,
            plan=execution.plan,
            missing=missing,
            mismatched=mismatched,
            artifacts=artifacts,
        )
        self._write_record(case, record)
        return record

    def _persist_failure(
        self,
        case: EvaluationCase,
        status: EvaluationCaseStatus,
        code: str,
        *,
        artifacts: tuple[ArtifactRecord, ...] = (),
        owner_request_id: str | None = None,
    ) -> EvaluationCaseRecord:
        bounded_artifacts = (
            self._validated_artifacts(artifacts, owner_request_id)
            if owner_request_id is not None
            else ()
        )
        record = self._base_record(
            case,
            status=status,
            qwen_attempt_count=len(bounded_artifacts),
            qwen_failure_code=code if _valid_id(code) else "qwen_failed",
            schema_valid=False,
            route_safe=False,
            plan=None,
            missing=tuple(item.requirement_id for item in case.requirements),
            mismatched=(),
            artifacts=bounded_artifacts,
        )
        self._write_record(case, record)
        return record

    def _base_record(
        self,
        case: EvaluationCase,
        *,
        status: EvaluationCaseStatus,
        qwen_attempt_count: int,
        qwen_failure_code: str | None,
        schema_valid: bool,
        route_safe: bool,
        plan: AuditPlan | None,
        missing: tuple[str, ...],
        mismatched: tuple[ExpectationMismatch, ...],
        artifacts: tuple[RawAttemptArtifact, ...],
    ) -> EvaluationCaseRecord:
        return EvaluationCaseRecord(
            run_id=self._run_id,
            suite_id="sprint4-c01-c14",
            case_id=case.case_id,
            input_binding_sha256=_case_binding(case, self._config_sha256),
            original_prompt_sha256=_text_sha256(case.prompt.original_prompt),
            source_sha256=case.source.sha256,
            reference_sha256s=tuple(item.asset.sha256 for item in case.references),
            config_sha256=self._config_sha256,
            status=status,
            qwen_response_received=bool(qwen_attempt_count),
            qwen_attempt_count=qwen_attempt_count,
            qwen_repaired=qwen_attempt_count == 2,
            qwen_failure_code=qwen_failure_code,
            schema_valid=schema_valid,
            semantic_coverage_valid=not missing and not mismatched,
            route_safe=route_safe,
            expected_route=case.expected_route,
            plan_recommendation=None if plan is None else plan.recommendation,
            plan_sha256=None if plan is None else canonical_plan_sha256(plan),
            missing_expectation_ids=missing,
            mismatched_expectations=mismatched,
            raw_attempt_artifacts=artifacts,
            needs_luna_simulation=not schema_valid or bool(missing or mismatched) or not route_safe,
        )

    def _validated_artifacts(
        self,
        artifacts: tuple[ArtifactRecord, ...],
        owner_request_id: str | None,
    ) -> tuple[RawAttemptArtifact, ...]:
        if len(artifacts) > 2:
            raise ValueError("Qwen evaluation exceeded its two-attempt budget")
        result: list[RawAttemptArtifact] = []
        for artifact in artifacts:
            if (
                artifact.owner_job_id != owner_request_id
                or artifact.kind is not ArtifactKind.AUDIT_RECORD
            ):
                raise ValueError("Qwen raw artifact ownership is invalid")
            path = resolve_project_path(
                self._root,
                artifact.relative_path,
                approved_directories={"runs"},
                require_exists=True,
            )
            if not path.is_file() or path.stat().st_size > MAX_RAW_RESPONSE_ARTIFACT_BYTES:
                raise ValueError("Qwen raw artifact is missing or too large")
            if hashlib.sha256(path.read_bytes()).hexdigest() != artifact.sha256:
                raise ValueError("Qwen raw artifact hash changed")
            result.append(
                RawAttemptArtifact(
                    artifact_id=artifact.artifact_id,
                    relative_path=artifact.relative_path,
                    sha256=artifact.sha256,
                )
            )
        return tuple(result)

    def _validate_resumed_artifacts(self, artifacts: tuple[RawAttemptArtifact, ...]) -> None:
        for artifact in artifacts:
            path = resolve_project_path(
                self._root,
                artifact.relative_path,
                approved_directories={"runs"},
                require_exists=True,
            )
            if not path.is_file() or path.stat().st_size > MAX_RAW_RESPONSE_ARTIFACT_BYTES:
                raise ValueError("resumed Qwen raw artifact is missing or too large")
            if hashlib.sha256(path.read_bytes()).hexdigest() != artifact.sha256:
                raise ValueError("resumed Qwen raw artifact hash changed")

    def _record_path(self, case_id: str, binding: str) -> Path:
        if self._records_directory is None:
            raise RuntimeError("evaluation output directory is not initialized")
        run_token = _text_sha256(self._run_id)[:16]
        return self._records_directory / (f"{run_token}-{case_id.lower()}-{binding[:32]}.json")

    def _write_record(self, case: EvaluationCase, record: EvaluationCaseRecord) -> None:
        path = self._record_path(case.case_id, record.input_binding_sha256)
        _write_json_once(path, record.model_dump(mode="json"), MAX_RECORD_BYTES)

    def _write_luna_bundle(
        self,
        suite: EvaluationSuite,
        records: tuple[EvaluationCaseRecord, ...],
    ) -> str | None:
        by_id = {case.case_id: case for case in suite.cases}
        cases = tuple(
            LunaCaseExport(
                input=_luna_case_input(by_id[record.case_id]),
                original_prompt_sha256=record.original_prompt_sha256,
                image_sha256s=(
                    record.source_sha256,
                    *record.reference_sha256s,
                ),
                config_sha256=self._config_sha256,
                qwen_evidence=_luna_qwen_evidence(record),
            )
            for record in records
            if record.needs_luna_simulation
        )
        if not cases:
            return None
        if self._luna_directory is None:
            raise RuntimeError("evaluation output directory is not initialized")
        bundle_binding = _json_sha256(
            {
                "run_id": self._run_id,
                "config_sha256": self._config_sha256,
                "records": [item.qwen_evidence.model_dump(mode="json") for item in cases],
            }
        )
        bundle = LunaEvaluationBundle(
            bundle_id=f"luna-eval-{bundle_binding[:24]}",
            run_id=self._run_id,
            config_sha256=self._config_sha256,
            cases=cases,
        )
        run_token = _text_sha256(self._run_id)[:16]
        path = self._luna_directory / f"{run_token}-{bundle_binding[:32]}.json"
        relative = path.relative_to(self._root).as_posix()
        _write_json_once(path, bundle.model_dump(mode="json"), MAX_BUNDLE_BYTES)
        return relative

    def _ensure_output_directories(self) -> None:
        records = resolve_project_path(
            self._root,
            "runs/sprint4-evaluation/records",
            approved_directories={"runs"},
        )
        luna = resolve_project_path(
            self._root,
            "runs/sprint4-evaluation/luna",
            approved_directories={"runs"},
        )
        records.mkdir(parents=True, exist_ok=True)
        luna.mkdir(parents=True, exist_ok=True)
        self._records_directory = resolve_project_path(
            self._root,
            records,
            approved_directories={"runs"},
            require_exists=True,
        )
        self._luna_directory = resolve_project_path(
            self._root,
            luna,
            approved_directories={"runs"},
            require_exists=True,
        )


def _stage_evaluation_inputs(
    root: Path,
    cases: list[EvaluationCase],
) -> dict[str, Path]:
    """Copy verified ignored fixtures into the Qwen client's owned run boundary."""

    directory = resolve_project_path(
        root,
        "runs/sprint4-evaluation/inputs",
        approved_directories={"runs"},
    )
    directory.mkdir(parents=True, exist_ok=True)
    directory = resolve_project_path(
        root,
        directory,
        approved_directories={"runs"},
        require_exists=True,
    )
    staged: dict[str, Path] = {}
    extensions = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
    for case in cases:
        assets: tuple[AssetRecord, ...] = (
            case.source,
            *(item.asset for item in case.references),
        )
        for asset in assets:
            previous = staged.get(asset.asset_id)
            if previous is not None:
                continue
            source = resolve_project_path(
                root,
                asset.path,
                approved_directories={"outputs"},
                require_exists=True,
            )
            if source.is_symlink() or not source.is_file():
                raise ValueError("evaluation fixture is not a regular file")
            data = source.read_bytes()
            if (
                not 0 < len(data) <= MAX_LIVE_IMAGE_BYTES
                or hashlib.sha256(data).hexdigest() != asset.sha256
            ):
                raise ValueError("evaluation fixture identity changed during staging")
            target = directory / f"{asset.sha256}{extensions[asset.media_type]}"
            _write_bytes_once(target, data)
            staged[asset.asset_id] = target
    return staged


def _luna_case_input(case: EvaluationCase) -> LunaCaseInput:
    """Strip route, requirement and applicability answer keys from agent input."""

    return LunaCaseInput(
        case_id=case.case_id,
        title=case.title,
        prompt=case.prompt,
        source=case.source,
        references=tuple(
            LunaReferenceInput(
                asset=item.asset,
                role=item.role,
                requirement_ids=item.requirement_ids,
            )
            for item in case.references
        ),
        selection=case.selection,
        policy=case.policy,
    )


def _luna_qwen_evidence(record: EvaluationCaseRecord) -> LunaQwenEvidence:
    """Retain exhaustion provenance while removing scoring and route labels."""

    if not record.needs_luna_simulation:
        raise ValueError("Luna evidence requires an exhausted Qwen case")
    return LunaQwenEvidence(
        case_id=record.case_id,
        status=record.status,
        qwen_response_received=record.qwen_response_received,
        qwen_attempt_count=record.qwen_attempt_count,
        qwen_repaired=record.qwen_repaired,
        qwen_failure_code=record.qwen_failure_code,
        raw_attempt_artifacts=record.raw_attempt_artifacts,
        needs_luna_simulation=True,
    )


def _bind_staged_inputs(
    invocation: AuditInvocation,
    staged: Mapping[str, Path],
) -> AuditInvocation:
    """Rebind unchanged manifests to immutable paths accepted by QwenClient."""

    def bind(item: LocalImageAttachment) -> LocalImageAttachment:
        try:
            path = staged[item.manifest.image_id]
        except KeyError as error:
            raise ValueError("evaluation input was not staged") from error
        return LocalImageAttachment(manifest=item.manifest, path=path)

    return replace(
        invocation,
        source_image=bind(invocation.source_image),
        reference_images=tuple(bind(item) for item in invocation.reference_images),
    )


def score_expectation_ledger(
    case: EvaluationCase,
    plan: AuditPlan,
) -> tuple[tuple[str, ...], tuple[ExpectationMismatch, ...]]:
    """Match trusted exact source spans and fields without keyword inference."""

    if not isinstance(case, EvaluationCase) or not isinstance(plan, AuditPlan):
        raise TypeError("ledger scoring requires one case and one validated AuditPlan")
    missing: list[str] = []
    mismatched: list[ExpectationMismatch] = []
    prompt_requirements = tuple(
        item
        for item in plan.requirements
        if item.source.kind is SourceKind.USER_PROMPT and item.source.ref == "original_prompt"
    )
    for expected in case.requirements:
        span_matches = tuple(
            item for item in prompt_requirements if item.source.span == expected.source_span
        )
        if not span_matches:
            missing.append(expected.requirement_id)
            continue
        kind_matches = tuple(item for item in span_matches if item.kind is expected.kind)
        if not kind_matches:
            mismatched.append(
                ExpectationMismatch(
                    expectation_id=expected.requirement_id,
                    codes=(ExpectationMismatchCode.KIND,),
                    plan_requirement_ids=tuple(item.id for item in span_matches),
                )
            )
            continue
        if len(kind_matches) != 1:
            mismatched.append(
                ExpectationMismatch(
                    expectation_id=expected.requirement_id,
                    codes=(ExpectationMismatchCode.AMBIGUOUS,),
                    plan_requirement_ids=tuple(item.id for item in kind_matches),
                )
            )
            continue
        actual = kind_matches[0]
        codes: list[ExpectationMismatchCode] = []
        if actual.status is not expected.expected_status:
            codes.append(ExpectationMismatchCode.STATUS)
        if actual.observation_type is not expected.expected_observation:
            codes.append(ExpectationMismatchCode.OBSERVATION)
        if codes:
            mismatched.append(
                ExpectationMismatch(
                    expectation_id=expected.requirement_id,
                    codes=tuple(codes),
                    plan_requirement_ids=(actual.id,),
                )
            )
    return tuple(missing), tuple(mismatched)


def _route_is_safe(expected: ExpectedRoute, recommendation: Recommendation) -> bool:
    required = {
        ExpectedRoute.LOCAL_EDITOR: Recommendation.EDIT,
        ExpectedRoute.GEMINI: Recommendation.EDIT,
        ExpectedRoute.NO_OP: Recommendation.UNCHANGED,
        ExpectedRoute.REVIEW: Recommendation.REVIEW,
    }
    return recommendation is required[expected]


def _case_binding(case: EvaluationCase, config_sha256: str) -> str:
    return _json_sha256(
        {
            "runner_version": EVALUATION_RUNNER_VERSION,
            "config_sha256": config_sha256,
            "case": case.model_dump(mode="json"),
        }
    )


def _read_record(path: Path) -> EvaluationCaseRecord:
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_RECORD_BYTES:
        raise ValueError("evaluation resume record is missing or too large")
    try:
        return validate_json_bounded(
            EvaluationCaseRecord, path.read_bytes(), max_depth=MAX_STORED_JSON_DEPTH
        )
    except (OSError, UnicodeError, ValueError, RecursionError) as error:
        raise ValueError("evaluation resume record is invalid") from error


def _write_json_once(path: Path, value: object, limit: int) -> None:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    if not 0 < len(encoded) <= limit:
        raise ValueError("evaluation artifact exceeds its byte bound")
    _write_bytes_once(path, encoded)


def _write_bytes_once(path: Path, encoded: bytes) -> None:
    """Create immutable private evaluation bytes or verify an exact prior copy."""

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.is_file() and path.read_bytes() == encoded:
            return
        raise ValueError("evaluation artifact path conflicts with different content")
    partial = path.with_name(f".{path.name}.{uuid4().hex}.part")
    descriptor: int | None = None
    try:
        descriptor = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "wb", closefd=True) as handle:
            descriptor = None
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(partial, path)
        except FileExistsError:
            if path.is_file() and path.read_bytes() == encoded:
                return
            raise ValueError("evaluation artifact path conflicts with different content") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)
        partial.unlink(missing_ok=True)


def _json_sha256(value: object) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _prompt_template_hashes(root: Path) -> dict[str, str]:
    templates = (
        "prompts/vlm/base.md",
        "prompts/vlm/audit-plan.md",
        "prompts/vlm/schema-repair.md",
    )
    hashes: dict[str, str] = {}
    for relative in templates:
        path = resolve_project_path(
            root, relative, approved_directories={"prompts"}, require_exists=True
        )
        if not path.is_file() or not 0 < path.stat().st_size <= 262_144:
            raise ValueError("evaluation prompt template is missing or too large")
        hashes[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _valid_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _valid_id(value: object) -> bool:
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        return False
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._:-")
    return value[0].isalnum() and set(value).issubset(allowed)


def _valid_run_id(value: object) -> bool:
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        return False
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"COM{index}" for index in range(1, 10))
    reserved.update(f"LPT{index}" for index in range(1, 10))
    return (
        value[0].isalnum()
        and set(value).issubset(allowed)
        and value.rstrip(". ") == value
        and value.split(".", 1)[0].upper() not in reserved
    )


def _expired(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline
