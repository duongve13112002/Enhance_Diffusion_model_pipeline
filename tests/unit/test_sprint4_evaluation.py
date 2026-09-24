"""CPU contract tests for the bounded Qwen-first Sprint 4 evaluation runner."""

from __future__ import annotations

import hashlib
import io
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from PIL import Image

from image_correction.audit_plan import AuditPlan, Recommendation
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
)
from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.evaluation_cases import (
    EXPECTED_CASE_IDS,
    AssetRecord,
    EvaluationCase,
    EvaluationSuite,
    ExpectedRoute,
    load_evaluation_suite,
)
from image_correction.orchestration import ArtifactKind, ArtifactRecord
from image_correction.sprint4_evaluation import (
    EvaluationCaseStatus,
    ExpectationMismatchCode,
    LunaEvaluationBundle,
    Sprint4EvaluationResult,
    Sprint4EvaluationRunner,
    _stage_evaluation_inputs,
    managed_sprint4_evaluation_runner,
)
from image_correction.vlm_prompts import RenderedVlmPrompt

CONFIG_SHA256 = "a" * 64


def test_managed_evaluation_rejects_missing_vision_profile(project_root: Path) -> None:
    resolved = load_runtime_settings(
        project_root / "configs/external-embeddings.example.yaml",
        project_root,
    )
    assert resolved.settings.vision is None

    with pytest.raises(ConfigurationError, match="Qwen vision profile is not configured"):
        managed_sprint4_evaluation_runner(resolved, run_id="missing-qwen-profile")


@dataclass(frozen=True, slots=True)
class _SuiteService:
    base_url: str = "http://127.0.0.1:8199/v1"


@pytest.fixture
def evaluation_suite(project_root: Path) -> EvaluationSuite:
    """Load immutable metadata without requiring ignored live image fixtures in CI."""

    return load_evaluation_suite(project_root, strict_live=False)


@pytest.fixture
def evaluation_root(
    project_tmp: Path,
    evaluation_suite: EvaluationSuite,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Path]:
    """Keep artifacts local while asserting that the runner requests strict live loading."""

    root = project_tmp / "sprint4-runner"
    root.mkdir()
    strict_live_requests: list[bool] = []

    def load_for_runner(
        requested_root: str | Path,
        _manifest_path: str | Path,
        *,
        strict_live: bool,
    ) -> EvaluationSuite:
        assert Path(requested_root).resolve() == root.resolve()
        strict_live_requests.append(strict_live)
        return evaluation_suite

    monkeypatch.setattr(
        "image_correction.sprint4_evaluation.load_evaluation_suite",
        load_for_runner,
    )
    yield root
    assert strict_live_requests
    assert all(strict_live_requests)


def _recommendation(case: EvaluationCase) -> Recommendation:
    if case.expected_route in {ExpectedRoute.LOCAL_EDITOR, ExpectedRoute.GEMINI}:
        return Recommendation.EDIT
    if case.expected_route is ExpectedRoute.NO_OP:
        return Recommendation.UNCHANGED
    return Recommendation.REVIEW


def _validated_plan(
    invocation: AuditInvocation,
    case: EvaluationCase,
    *,
    recommendation: Recommendation | None = None,
    omit_expectation_ids: frozenset[str] = frozenset(),
    status_overrides: dict[str, tuple[str, str]] | None = None,
) -> AuditPlan:
    """Create test output only through the production trusted-context validator."""

    overrides = status_overrides or {}
    requirements: list[dict[str, Any]] = []
    violated_ids: list[str] = []
    for index, expectation in enumerate(case.requirements, start=1):
        if expectation.requirement_id in omit_expectation_ids:
            continue
        status, observation = overrides.get(
            expectation.requirement_id,
            (expectation.expected_status.value, expectation.expected_observation.value),
        )
        requirement_id = f"plan-{case.case_id.lower()}-q{index}"
        requirements.append(
            {
                "id": requirement_id,
                "kind": expectation.kind.value,
                "text": expectation.text,
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": expectation.source_span,
                },
                "depends_on": [],
                "status": status,
                "evidence": f"Bounded fixture evidence for {expectation.requirement_id}.",
                "observation_type": observation,
            }
        )
        if status == "violated":
            violated_ids.append(requirement_id)

    selected_recommendation = recommendation or _recommendation(case)
    entities: list[dict[str, Any]] = []
    regions: list[dict[str, Any]] = []
    edits: list[dict[str, Any]] = []
    open_questions: list[str] = []
    if selected_recommendation is Recommendation.EDIT:
        assert violated_ids, "edit-route fixtures must retain a violated requirement"
        entity_id = f"plan-{case.case_id.lower()}-entity"
        region_id = f"plan-{case.case_id.lower()}-region"
        entities.append(
            {
                "id": entity_id,
                "description": "The visible source subject used by this contract test.",
                "visibility": "visible",
                "box_xyxy_norm": [0.1, 0.1, 0.9, 0.9],
            }
        )
        regions.append(
            {
                "id": region_id,
                "kind": "existing",
                "target_entity_ids": [entity_id],
                "sam_text": "visible source subject",
                "selection": "one",
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Ground the bounded fixture edit without adding placement evidence.",
            }
        )
        edits.append(
            {
                "id": f"plan-{case.case_id.lower()}-edit",
                "requirement_ids": violated_ids,
                "operation": "attribute",
                "target_entity_ids": [entity_id],
                "region_ids": [region_id],
                "reference_ids": [],
                "change_instruction": "Correct only the listed violated fixture requirements.",
                "preserve_content": ["All unrelated source content"],
            }
        )
    elif selected_recommendation is Recommendation.REVIEW:
        open_questions.append("A reviewer must resolve the remaining bounded condition.")

    payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": requirements,
        "entities": entities,
        "knowledge_decisions": [],
        "regions": regions,
        "edits": edits,
        "retrieval_requests": [],
        "recommendation": selected_recommendation.value,
        "open_questions": open_questions,
        "coverage_notes": "Strict test output validated against the real invocation context.",
    }
    return AuditPlan.validate_payload(payload, context=invocation.validation_context())


def _raw_artifact(root: Path, request_id: str, *, attempt: int = 1) -> ArtifactRecord:
    run_directory = f"runs/{request_id}"
    relative_path = f"{run_directory}/raw-audit-{attempt}.json"
    path = root / relative_path
    content = json.dumps(
        {"attempt": attempt, "request_id": request_id},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        assert path.read_bytes() == content
    else:
        path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    return ArtifactRecord(
        artifact_id=f"raw-{request_id}-{attempt}",
        owner_job_id=request_id,
        kind=ArtifactKind.AUDIT_RECORD,
        run_directory=run_directory,
        relative_path=relative_path,
        sha256=digest,
    )


def _execution(
    root: Path,
    invocation: AuditInvocation,
    case: EvaluationCase,
    *,
    recommendation: Recommendation | None = None,
    omit_expectation_ids: frozenset[str] = frozenset(),
    status_overrides: dict[str, tuple[str, str]] | None = None,
    repaired: bool = False,
) -> AuditExecution:
    plan = _validated_plan(
        invocation,
        case,
        recommendation=recommendation,
        omit_expectation_ids=omit_expectation_ids,
        status_overrides=status_overrides,
    )
    prompt_text = invocation.request.original_prompt
    prompt = RenderedVlmPrompt(
        stage="audit_plan",
        system_text="Bounded CPU test prompt.",
        user_text=prompt_text,
        images=tuple(item.manifest for item in invocation.images),
        templates=(),
        system_utf8_bytes=len(b"Bounded CPU test prompt."),
        user_utf8_bytes=len(prompt_text.encode("utf-8")),
    )
    return AuditExecution(
        plan=plan,
        raw_response_artifacts=tuple(
            _raw_artifact(root, invocation.request.request_id, attempt=attempt)
            for attempt in range(1, 3 if repaired else 2)
        ),
        prompt=prompt,
        repaired=repaired,
    )


def _runner(
    root: Path,
    *,
    run_id: str,
    config_sha256: str = CONFIG_SHA256,
    service_context: Any,
    audit_case: Any,
) -> Sprint4EvaluationRunner:
    def stage_test_inputs(root_path: Path, cases: list[EvaluationCase]) -> dict[str, Path]:
        directory = root_path / "runs" / "sprint4-evaluation" / "inputs"
        directory.mkdir(parents=True, exist_ok=True)
        staged: dict[str, Path] = {}
        for case in cases:
            for asset in (case.source, *(item.asset for item in case.references)):
                path = directory / f"{asset.sha256}.fixture"
                path.write_bytes(b"test-fixture")
                staged[asset.asset_id] = path
        return staged

    return Sprint4EvaluationRunner(
        project_root=root,
        run_id=run_id,
        config_sha256=config_sha256,
        service_context=service_context,
        audit_case=audit_case,
        input_stager=stage_test_inputs,
    )


def test_production_input_stager_copies_exact_fixture_into_run_boundary(
    project_tmp: Path,
    evaluation_suite: EvaluationSuite,
) -> None:
    root = project_tmp / "input-staging"
    fixture_directory = root / "outputs" / "sprint4" / "fixtures"
    fixture_directory.mkdir(parents=True)
    buffer = io.BytesIO()
    Image.new("RGB", (8, 6), (10, 20, 30)).save(buffer, format="PNG")
    data = buffer.getvalue()
    fixture = fixture_directory / "synthetic.png"
    fixture.write_bytes(data)
    asset = AssetRecord(
        asset_id="synthetic-source",
        path="outputs/sprint4/fixtures/synthetic.png",
        sha256=hashlib.sha256(data).hexdigest(),
        width=8,
        height=6,
        media_type="image/png",
    )
    case = evaluation_suite.cases[0].model_copy(update={"source": asset, "references": ()})

    first = _stage_evaluation_inputs(root, [case])
    second = _stage_evaluation_inputs(root, [case])

    target = first[asset.asset_id]
    assert second == first
    assert target.relative_to(root).parts[:3] == ("runs", "sprint4-evaluation", "inputs")
    assert target.read_bytes() == data


def test_order_prompt_fidelity_two_way_overlap_and_one_suite_lease(
    evaluation_root: Path,
    evaluation_suite: EvaluationSuite,
) -> None:
    by_id = {case.case_id: case for case in evaluation_suite.cases}
    service = _SuiteService()
    service_events: list[str] = []
    observed_prompts: dict[str, tuple[str, str]] = {}
    observed_services: list[object] = []
    active = 0
    maximum_active = 0
    lock = threading.Lock()
    first_pair_entered = threading.Event()
    release = threading.Event()

    @contextmanager
    def service_context() -> Iterator[object]:
        service_events.append("start")
        try:
            yield service
        finally:
            service_events.append("stop")

    def audit_case(invocation: AuditInvocation, leased_service: object) -> AuditExecution:
        nonlocal active, maximum_active
        metadata = dict(invocation.request.upstream_metadata)
        assert set(metadata) == {"evaluation_suite", "case_id", "prompt_format"}
        assert not hasattr(invocation, "expectations")
        assert not hasattr(invocation, "expected_route")
        case_id = str(metadata["case_id"])
        case = by_id[case_id]
        observed_prompts[case_id] = (
            invocation.request.original_prompt,
            str(metadata["prompt_format"]),
        )
        observed_services.append(leased_service)
        for attachment in invocation.images:
            staged_path = Path(attachment.path).resolve(strict=True)
            relative = staged_path.relative_to(evaluation_root.resolve())
            assert relative.parts[:3] == ("runs", "sprint4-evaluation", "inputs")
        with lock:
            active += 1
            maximum_active = max(maximum_active, active)
            if active == 2:
                first_pair_entered.set()
        assert release.wait(timeout=5)
        try:
            return _execution(
                evaluation_root,
                invocation,
                case,
                repaired=case_id == "C14",
            )
        finally:
            with lock:
                active -= 1

    outcome: dict[str, Sprint4EvaluationResult] = {}
    errors: list[BaseException] = []

    def invoke() -> None:
        try:
            outcome["result"] = _runner(
                evaluation_root,
                run_id=f"matrix-{uuid4().hex}",
                service_context=service_context,
                audit_case=audit_case,
            ).run(resume=False)
        except BaseException as error:
            errors.append(error)

    caller = threading.Thread(target=invoke)
    caller.start()
    assert first_pair_entered.wait(timeout=5)
    release.set()
    caller.join(timeout=15)
    assert not caller.is_alive()
    assert errors == []

    result = outcome["result"]
    assert tuple(record.case_id for record in result.records) == EXPECTED_CASE_IDS
    assert all(record.status is EvaluationCaseStatus.COMPLETED for record in result.records), [
        (record.case_id, record.status, record.qwen_failure_code)
        for record in result.records
        if record.status is not EvaluationCaseStatus.COMPLETED
    ]
    assert result.records[-1].qwen_repaired
    assert result.records[-1].qwen_attempt_count == 2
    assert result.luna_bundle_path is None
    assert maximum_active == 2
    assert service_events == ["start", "stop"]
    assert observed_services == [service] * 14
    assert observed_prompts == {
        case.case_id: (case.prompt.original_prompt, case.prompt.declared_format.value)
        for case in evaluation_suite.cases
    }
    assert {format_name for _, format_name in observed_prompts.values()} == {
        "natural_language",
        "tags",
        "json",
        "xml",
    }


def test_one_audit_failure_is_isolated_and_preserves_raw_attempt(
    evaluation_root: Path,
    evaluation_suite: EvaluationSuite,
) -> None:
    by_id = {case.case_id: case for case in evaluation_suite.cases}
    events: list[str] = []

    @contextmanager
    def service_context() -> Iterator[object]:
        events.append("start")
        try:
            yield _SuiteService()
        finally:
            events.append("stop")

    def audit_case(invocation: AuditInvocation, _service: object) -> AuditExecution:
        case_id = str(invocation.request.upstream_metadata["case_id"])
        if case_id == "C05":
            artifact = _raw_artifact(evaluation_root, invocation.request.request_id)
            raise AuditExecutionError("response_validation_failed", (artifact,))
        return _execution(evaluation_root, invocation, by_id[case_id])

    result = _runner(
        evaluation_root,
        run_id=f"isolation-{uuid4().hex}",
        service_context=service_context,
        audit_case=audit_case,
    ).run(resume=False)

    failed = result.records[4]
    assert failed.case_id == "C05"
    assert failed.status is EvaluationCaseStatus.QWEN_FAILED
    assert failed.qwen_failure_code == "response_validation_failed"
    assert failed.qwen_attempt_count == 1
    assert len(failed.raw_attempt_artifacts) == 1
    assert all(
        record.status is EvaluationCaseStatus.COMPLETED
        for record in (*result.records[:4], *result.records[5:])
    ), [
        (record.case_id, record.status, record.qwen_failure_code)
        for record in (*result.records[:4], *result.records[5:])
        if record.status is not EvaluationCaseStatus.COMPLETED
    ]
    assert events == ["start", "stop"]


def test_schema_semantic_and_route_results_gate_luna_export(
    evaluation_root: Path,
    evaluation_suite: EvaluationSuite,
) -> None:
    by_id = {case.case_id: case for case in evaluation_suite.cases}

    @contextmanager
    def service_context() -> Iterator[object]:
        yield _SuiteService()

    def audit_case(invocation: AuditInvocation, _service: object) -> AuditExecution:
        case_id = str(invocation.request.upstream_metadata["case_id"])
        case = by_id[case_id]
        if case_id == "C01":
            artifact = _raw_artifact(evaluation_root, invocation.request.request_id)
            raise AuditExecutionError("response_validation_failed", (artifact,))
        if case_id == "C02":
            return _execution(
                evaluation_root,
                invocation,
                case,
                omit_expectation_ids=frozenset({"c02-q3"}),
            )
        if case_id == "C03":
            return _execution(
                evaluation_root,
                invocation,
                case,
                status_overrides={"c03-q2": ("violated", "visible")},
            )
        if case_id == "C04":
            return _execution(
                evaluation_root,
                invocation,
                case,
                recommendation=Recommendation.REVIEW,
            )
        return _execution(evaluation_root, invocation, case)

    result = _runner(
        evaluation_root,
        run_id=f"gates-{uuid4().hex}",
        service_context=service_context,
        audit_case=audit_case,
    ).run(resume=False)
    records = {record.case_id: record for record in result.records}

    assert not records["C01"].schema_valid
    assert records["C01"].qwen_failure_code == "response_validation_failed"
    assert records["C02"].schema_valid and records["C02"].route_safe
    assert records["C02"].missing_expectation_ids == ("c02-q3",)
    assert records["C03"].schema_valid and records["C03"].route_safe
    assert records["C03"].mismatched_expectations[0].codes == (ExpectationMismatchCode.STATUS,)
    assert records["C04"].schema_valid and records["C04"].semantic_coverage_valid
    assert not records["C04"].route_safe
    assert all(records[case_id].needs_luna_simulation for case_id in EXPECTED_CASE_IDS[:4])
    assert all(not records[case_id].needs_luna_simulation for case_id in EXPECTED_CASE_IDS[4:])

    assert result.luna_bundle_path is not None
    bundle = LunaEvaluationBundle.model_validate_json(
        (evaluation_root / result.luna_bundle_path).read_text(encoding="utf-8")
    )
    assert bundle.label == "non_production_luna_agent_simulation"
    assert not bundle.runtime_service
    assert tuple(item.input.case_id for item in bundle.cases) == EXPECTED_CASE_IDS[:4]
    for item in bundle.cases:
        assert (
            item.original_prompt_sha256
            == hashlib.sha256(item.input.prompt.original_prompt.encode("utf-8")).hexdigest()
        )
        assert item.image_sha256s == (
            item.input.source.sha256,
            *(reference.asset.sha256 for reference in item.input.references),
        )
        assert item.config_sha256 == CONFIG_SHA256
        assert item.qwen_evidence.needs_luna_simulation
        exported = item.input.model_dump(mode="json")
        assert not {
            "requirements",
            "expected_route",
            "expected_terminal",
            "providers",
        } & set(exported)
        assert all(
            not {
                "expected_applicability",
                "rejection_reason",
                "send_to_editor",
            }
            & set(reference)
            for reference in exported["references"]
        )
        qwen_export = item.qwen_evidence.model_dump(mode="json")
        assert not {
            "expected_route",
            "plan_recommendation",
            "missing_expectation_ids",
            "mismatched_expectations",
            "semantic_coverage_valid",
            "route_safe",
        } & set(qwen_export)
    assert bundle.import_policy == "reviewed_replay_only"


@pytest.mark.parametrize(
    ("run_options", "expected_status", "failure_code"),
    (
        pytest.param(
            {"cancellation_requested": lambda: True},
            EvaluationCaseStatus.CANCELLED,
            "cancelled",
            id="cancelled",
        ),
        pytest.param(
            {"deadline_monotonic": 0.0},
            EvaluationCaseStatus.TIMED_OUT,
            "deadline_exceeded",
            id="deadline",
        ),
    ),
)
def test_pre_dispatch_stop_never_leases_or_audits(
    evaluation_root: Path,
    run_options: dict[str, Any],
    expected_status: EvaluationCaseStatus,
    failure_code: str,
) -> None:
    service_calls = 0
    audit_calls = 0

    def service_context() -> Any:
        nonlocal service_calls
        service_calls += 1
        raise AssertionError("pre-dispatch stop must not acquire a service lease")

    def audit_case(_invocation: AuditInvocation, _service: object) -> AuditExecution:
        nonlocal audit_calls
        audit_calls += 1
        raise AssertionError("pre-dispatch stop must not call Qwen")

    result = _runner(
        evaluation_root,
        run_id=f"stop-{uuid4().hex}",
        service_context=service_context,
        audit_case=audit_case,
    ).run(resume=False, **run_options)

    assert service_calls == 0
    assert audit_calls == 0
    assert tuple(record.case_id for record in result.records) == EXPECTED_CASE_IDS
    assert all(record.status is expected_status for record in result.records)
    assert all(record.qwen_failure_code == failure_code for record in result.records)
    assert all(record.needs_luna_simulation for record in result.records)


def test_resume_reuses_only_exact_input_and_config_hashes(
    evaluation_root: Path,
    evaluation_suite: EvaluationSuite,
) -> None:
    by_id = {case.case_id: case for case in evaluation_suite.cases}
    calls: list[str] = []
    lease_count = 0

    @contextmanager
    def service_context() -> Iterator[object]:
        nonlocal lease_count
        lease_count += 1
        yield _SuiteService()

    def audit_case(invocation: AuditInvocation, _service: object) -> AuditExecution:
        case_id = str(invocation.request.upstream_metadata["case_id"])
        calls.append(case_id)
        return _execution(evaluation_root, invocation, by_id[case_id])

    run_id = f"resume-{uuid4().hex}"
    first = _runner(
        evaluation_root,
        run_id=run_id,
        service_context=service_context,
        audit_case=audit_case,
    ).run(resume=True)
    assert first.resumed_case_ids == ()
    assert sorted(calls) == list(EXPECTED_CASE_IDS)
    assert lease_count == 1

    calls.clear()
    resumed = _runner(
        evaluation_root,
        run_id=run_id,
        service_context=service_context,
        audit_case=audit_case,
    ).run(resume=True)
    assert resumed.resumed_case_ids == EXPECTED_CASE_IDS
    assert resumed.record_paths == first.record_paths
    assert calls == []
    assert lease_count == 1

    calls.clear()
    changed_config = _runner(
        evaluation_root,
        run_id=run_id,
        config_sha256="b" * 64,
        service_context=service_context,
        audit_case=audit_case,
    ).run(resume=True)
    assert changed_config.resumed_case_ids == ()
    assert changed_config.record_paths != first.record_paths
    assert tuple(record.input_binding_sha256 for record in changed_config.records) != tuple(
        record.input_binding_sha256 for record in first.records
    )
    assert sorted(calls) == list(EXPECTED_CASE_IDS)
    assert lease_count == 2
