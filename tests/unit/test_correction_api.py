"""ASGI tests for pre-registered reviewed correction execution."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import math
import threading

import httpx
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_api import (
    ExecutionBinaryMetadata,
    ExecutionPayloadRole,
    ReviewedCorrectionBinding,
    ReviewedCorrectionExecutionEnvelope,
    reviewed_editor_metadata_sha256,
)
from image_correction.correction_composition import ReviewedCorrectionComposer
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    SupportStatus,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategyName,
)
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.evaluation_replay import (
    ReplayExpectations,
    canonical_plan_sha256,
    import_reviewed_plan_replay,
)
from image_correction.support_assembly import SupportAssemblyRequest
from image_correction.verification_contracts import FrozenPreservationGoal, FrozenRequirement
from tests.config_factories import make_correction_api_limits, make_correction_app

PROMPT = "A red square. private prompt must not be echoed"
PROMPT_SHA256 = hashlib.sha256(PROMPT.encode()).hexdigest()
CONFIG_SHA256 = "c" * 64


@pytest.mark.asyncio
async def test_depth_admission_validate_and_execute_refuse_with_422(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.json_depth as depth_module

    app = make_correction_app(resolver=lambda _identifier: None)
    payload = b'{"sentinel-r3-private":' + b"[" * 33 + b"0" + b"]" * 33 + b"}"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:

        def forbidden(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("recursive parser reached")

        with monkeypatch.context() as patch:
            patch.setattr(depth_module.json, "loads", forbidden)
            patch.setattr(ReviewedCorrectionExecutionEnvelope, "model_validate_json", forbidden)
            validated = await client.post(
                "/v1/reviewed-corrections/validate",
                content=payload,
                headers={"content-type": "application/json"},
            )
            executed = await client.post(
                "/v1/reviewed-corrections/execute",
                files={"metadata": (None, payload, "application/json")},
            )
    for response in (validated, executed):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "reviewed_execution_invalid"
        assert response.json()["error"]["retryable"] is False
        assert "sentinel-r3-private" not in response.text


@pytest.mark.asyncio
async def test_stored_authorization_depth_refusal_is_422_not_registry_500() -> None:
    from image_correction.reviewed_authorizations import decode_reviewed_execution_authorization

    def resolver(_identity: str) -> None:
        decode_reviewed_execution_authorization(b"[" * 65 + b"0" + b"]" * 65)

    work = no_op_work("r3-depth-job")
    item = envelope("execution-depth", work)
    app = make_correction_app(resolver=resolver)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        result = await client.post("/v1/reviewed-corrections/execute", files=multipart(item))
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "reviewed_execution_invalid"
    assert result.json()["error"]["retryable"] is False


def png() -> bytes:
    image = Image.new("RGB", (4, 3), "red")
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


SOURCE = png()
SOURCE_SHA256 = hashlib.sha256(SOURCE).hexdigest()


def no_op_work(job_id: str) -> CorrectionPipelineInput:
    context = AuditPlanValidationContext.model_validate(
        {
            "original_prompt": PROMPT,
            "user_selection_sources": {},
            "approved_standard_sources": {},
            "system_default_sources": {},
            "knowledge_candidate_ids": [],
            "reference_ids": [],
            "reference_requirement_allowlist": {},
            "policy": {},
        }
    )
    plan_payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "attribute",
                "text": "The square is red.",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "red square",
                },
                "depends_on": [],
                "status": "satisfied",
                "evidence": "The square is visibly red.",
                "observation_type": "visible",
            }
        ],
        "entities": [],
        "knowledge_decisions": [],
        "regions": [],
        "edits": [],
        "retrieval_requests": [],
        "recommendation": "unchanged",
        "open_questions": [],
        "coverage_notes": "The sole requirement is satisfied.",
    }
    validated = AuditPlan.validate_payload(plan_payload, context=context)
    artifact = {
        "plan": plan_payload,
        "provenance": {
            "replay_id": "replay-1",
            "plan_id": "plan-1",
            "evidence_source": "qwen_live",
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen3.5-2b",
            "prompt_revision": "V06",
            "prompt_sha256": PROMPT_SHA256,
            "source_sha256": SOURCE_SHA256,
            "config_sha256": CONFIG_SHA256,
            "plan_sha256": canonical_plan_sha256(validated),
            "reviewed": True,
            "frozen": True,
            "reviewed_by": "reviewer-1",
        },
    }
    replay = import_reviewed_plan_replay(
        artifact,
        context=context,
        expected=ReplayExpectations(
            evidence_source="qwen_live",
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            reviewed_by="reviewer-1",
            prompt_revision="V06",
            prompt_sha256=PROMPT_SHA256,
            source_sha256=SOURCE_SHA256,
            config_sha256=CONFIG_SHA256,
        ),
    )
    return CorrectionPipelineInput(
        job_id=job_id,
        reviewed_plan=replay,
        config_sha256=CONFIG_SHA256,
        support_status=SupportStatus.READY,
        requirements=(FrozenRequirement(requirement_id="q1", mandatory=True),),
        requested_preservation_mode="semantic",
        preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
    )


def no_op_pipeline(heavy_calls: list[str]) -> CorrectionPipeline:
    def unexpected(*_args: object) -> object:
        heavy_calls.append("called")
        raise AssertionError("no-op must not invoke a heavy stage")

    return CorrectionPipeline(
        editor=unexpected,  # type: ignore[arg-type]
        technical_verifier=unexpected,  # type: ignore[arg-type]
        visual_verifier=unexpected,  # type: ignore[arg-type]
        preservation=NATIVE_ONLY_PRESERVATION,
    )


def envelope(execution_id: str, work: CorrectionPipelineInput, *, timeout: float = 1.0):
    provenance = work.reviewed_plan.provenance
    return ReviewedCorrectionExecutionEnvelope(
        execution_id=execution_id,
        job_id=work.job_id,
        replay_id=provenance.replay_id,
        plan_id=provenance.plan_id,
        evidence_source=provenance.evidence_source.value,
        reviewed=True,
        frozen=True,
        prompt_sha256=provenance.prompt_sha256,
        source_sha256=SOURCE_SHA256,
        plan_sha256=provenance.plan_sha256,
        config_sha256=CONFIG_SHA256,
        timeout_seconds=timeout,
        payloads=(
            ExecutionBinaryMetadata(
                part_name="source",
                image_id="source-image",
                role=ExecutionPayloadRole.SOURCE,
                sha256=SOURCE_SHA256,
                media_type="image/png",
                size={"width": 4, "height": 3},
                byte_count=len(SOURCE),
            ),
        ),
    )


def multipart(item: ReviewedCorrectionExecutionEnvelope, source: bytes = SOURCE):
    return [
        (
            "metadata",
            ("metadata.json", item.model_dump_json().encode(), "application/json"),
        ),
        ("source", ("source.png", source, "image/png")),
    ]


def capabilities() -> EditorCapabilities:
    return EditorCapabilities(
        reference_manifest_required=False,
        capability_id="capability-1",
        backend_id="sdxl-inpaint",
        provider_id="local",
        model_id="sdxl-inpaint-0.1",
        model_revision="model-revision",
        runtime_revision="runtime-revision",
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.FIXED_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
    )


def edit_request(work: CorrectionPipelineInput) -> EditRequest:
    source = ImagePayload(
        descriptor=ImageDescriptor(
            image_id="source-image",
            role=ImageRole.SOURCE,
            sha256=SOURCE_SHA256,
            media_type=ImageMediaType.PNG,
            size={"width": 4, "height": 3},
            byte_count=len(SOURCE),
        ),
        data=SOURCE,
    )
    return EditRequest(
        request_id="request-1",
        plan_id=work.reviewed_plan.provenance.plan_id,
        plan_sha256=work.reviewed_plan.provenance.plan_sha256,
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id="q1",
                text="The square is red.",
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(
                preservation_id="preserve-1",
                text="Preserve the canvas.",
                mandatory=True,
            ),
        ),
        regions=(
            RegionBinding(
                region_id="region-1",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=("q1",),
                edit_ids=("edit-1",),
                source_sha256=SOURCE_SHA256,
                description="The visible square.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id="edit-1",
                requirement_ids=("q1",),
                region_ids=("region-1",),
                preservation_ids=("preserve-1",),
                change_instruction="Keep the square red.",
            ),
        ),
        selected_mask_transport=MaskTransport.NONE,
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.FIXED_SIZE),
        capabilities=capabilities(),
    )


def edit_work(job_id: str) -> CorrectionPipelineInput:
    base_work = no_op_work(job_id)
    request = edit_request(base_work)
    return CorrectionPipelineInput(
        job_id=base_work.job_id,
        reviewed_plan=base_work.reviewed_plan,
        config_sha256=base_work.config_sha256,
        support_status=SupportStatus.READY,
        edit_request=request,
        requirements=base_work.requirements,
        preservation_goals=(FrozenPreservationGoal(preservation_id="preserve-1", mandatory=True),),
        requested_preservation_mode="semantic",
        preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
    )


def edit_envelope(
    execution_id: str,
    work: CorrectionPipelineInput,
    *,
    timeout: float = 1.0,
) -> ReviewedCorrectionExecutionEnvelope:
    request = work.edit_request
    assert request is not None
    data = envelope(execution_id, work, timeout=timeout).model_dump(mode="json")
    data.update(
        capability_id=request.capabilities.capability_id,
        editor_metadata_sha256=reviewed_editor_metadata_sha256(request),
    )
    return ReviewedCorrectionExecutionEnvelope.model_validate(data)


@pytest.mark.asyncio
async def test_default_app_is_unconfigured_and_schema_discovery_loads_nothing() -> None:
    app = make_correction_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        ready = await client.get("/health/ready")
        schema = await client.get("/v1/schemas/reviewed-correction")
        capability = await client.get("/v1/editor-capabilities")

    assert ready.status_code == 503
    assert capability.status_code == 503
    assert schema.json()["assembly_mode"] == "prevalidated_reviewed_registry"
    assert schema.json()["direct_skipvalidation_assembly"] is False
    assert schema.json()["models_loaded"] is False
    assert schema.json()["receipt"]["properties"]["reason_codes"]["minItems"] == 1


@pytest.mark.asyncio
async def test_capability_discovery_is_injected_and_does_not_run_pipeline() -> None:
    calls = 0

    def provider() -> tuple[EditorCapabilities, ...]:
        nonlocal calls
        calls += 1
        return (capabilities(),)

    app = make_correction_app(capability_provider=provider)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/v1/editor-capabilities")

    assert response.status_code == 200 and calls == 1
    assert response.json()["models_loaded"] is False
    assert response.json()["capabilities"][0]["provider_id"] == "local"


@pytest.mark.asyncio
@pytest.mark.parametrize("candidate_deadline", [None, 100.75, 100.1, 99.0])
async def test_reviewed_execution_caps_candidate_deadline_to_request(
    monkeypatch: pytest.MonkeyPatch, candidate_deadline: float | None
) -> None:
    """Pre-registered API bindings have a work cap, with no candidate support context."""
    from types import SimpleNamespace

    import image_correction.correction_api as api_module

    monkeypatch.setattr(api_module, "time", SimpleNamespace(monotonic=lambda: 100.0))
    work = no_op_work("job-1").model_copy(update={"deadline_monotonic": candidate_deadline})
    heavy_calls: list[str] = []
    pipeline = no_op_pipeline(heavy_calls)
    monkeypatch.setattr(pipeline, "_monotonic", lambda: 100.0)
    seen: list[float | None] = []

    def run(work: CorrectionPipelineInput) -> CorrectionPipelineResult:
        seen.append(work.deadline_monotonic)
        return pipeline.run(work)

    binding = ReviewedCorrectionBinding("execution-cap", work, run)
    app = make_correction_app(resolver=lambda _identity: binding)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(envelope("execution-cap", work, timeout=0.25)),
        )
    if candidate_deadline == 99.0:
        assert response.status_code == 504
        assert seen == []
    else:
        assert response.status_code == 200
        assert seen == [min(100.25, candidate_deadline or 100.25)]
    assert heavy_calls == []


@pytest.mark.asyncio
async def test_reviewed_no_op_executes_real_pipeline_without_heavy_stage_or_image_echo() -> None:
    heavy_calls: list[str] = []
    work = no_op_work("job-1")
    pipeline = no_op_pipeline(heavy_calls)
    binding = ReviewedCorrectionBinding("execution-1", work, pipeline.run)
    app = make_correction_app(
        resolver=lambda identity: binding if identity == "execution-1" else None
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(envelope("execution-1", work)),
        )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "no_op"
    assert body["images_returned"] is False
    assert "data" not in response.text and PROMPT not in response.text
    assert repr(SOURCE) not in response.text
    assert not heavy_calls


@pytest.mark.asyncio
async def test_composed_reviewed_no_op_flows_through_the_correction_api() -> None:
    base = no_op_work("job-composed-no-op")
    support_request = SupportAssemblyRequest(
        job_id=base.job_id,
        source_image_id="source-image",
        source_bytes=SOURCE,
        reviewed_plan=base.reviewed_plan,
        capabilities=None,
        policy=CorrectionPolicy(),
        evidence=None,
        expected_sam_provenance=None,
        max_image_pixels=12,
        sam_timeout_seconds=120.0,
        sam_max_candidates=32,
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda _capability: None, host_contact_base_fraction=None
    ).compose(
        "execution-composed-no-op",
        support_request,
    )
    app = make_correction_app(resolver=lambda _identity: binding)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(envelope("execution-composed-no-op", binding.work)),
        )

    assert response.status_code == 200
    assert response.json()["status"] == "no_op"


@pytest.mark.asyncio
async def test_editor_metadata_must_match_prevalidated_registry_request_exactly() -> None:
    heavy_calls: list[str] = []
    work = edit_work("job-edit-binding")
    binding = ReviewedCorrectionBinding(
        "execution-edit-binding",
        work,
        no_op_pipeline(heavy_calls).run,
        lambda: None,
    )
    valid = edit_envelope("execution-edit-binding", work)
    spoofed_data = valid.model_dump(mode="json")
    spoofed_data["editor_metadata_sha256"] = "f" * 64
    spoofed = ReviewedCorrectionExecutionEnvelope.model_validate(spoofed_data)
    app = make_correction_app(resolver=lambda _identity: binding)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        accepted = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(valid),
        )
        rejected = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(spoofed),
        )

    assert accepted.status_code == 200
    assert rejected.status_code == 422
    assert not heavy_calls


def test_edit_binding_requires_physical_cleanup_but_no_op_may_omit_it() -> None:
    pipeline = no_op_pipeline([])
    with pytest.raises(ValueError, match="cancellation and cleanup"):
        ReviewedCorrectionBinding("edit-execution", edit_work("edit-job"), pipeline.run)

    async def invalid_async_cleanup() -> None:
        return None

    with pytest.raises(ValueError, match="synchronous bounded"):
        ReviewedCorrectionBinding(
            "async-cleanup-execution",
            edit_work("async-cleanup-job"),
            pipeline.run,
            invalid_async_cleanup,  # type: ignore[arg-type]
        )

    binding = ReviewedCorrectionBinding("noop-execution", no_op_work("noop-job"), pipeline.run)
    assert binding.available


@pytest.mark.asyncio
async def test_two_asgi_requests_overlap_real_pipeline_calls_without_global_lock() -> None:
    heavy_calls: list[str] = []
    pipeline = no_op_pipeline(heavy_calls)
    works = {f"execution-{index}": no_op_work(f"job-{index}") for index in (1, 2)}
    active = 0
    peak = 0
    lock = threading.Lock()
    # Both calls must be inside the runner at once: a serialized server never releases the
    # barrier and the first call fails, while a fixed sleep let a loaded runner finish one call
    # before the other started (Windows CI flake, run 41012752892).
    both_inside = threading.Barrier(2, timeout=30)

    def runner(work: CorrectionPipelineInput):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            both_inside.wait()
            return pipeline.run(work)
        finally:
            with lock:
                active -= 1

    bindings = {key: ReviewedCorrectionBinding(key, work, runner) for key, work in works.items()}
    app = make_correction_app(resolver=bindings.get)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        responses = await asyncio.gather(
            *(
                client.post(
                    "/v1/reviewed-corrections/execute",
                    files=multipart(envelope(key, work)),
                )
                for key, work in works.items()
            )
        )

    assert all(response.status_code == 200 for response in responses)
    assert peak == 2
    assert not heavy_calls


@pytest.mark.asyncio
async def test_same_reviewed_execution_is_single_consumption_under_concurrency() -> None:
    work = no_op_work("single-consumption-job")
    pipeline = no_op_pipeline([])
    entered = threading.Event()
    release = threading.Event()
    calls = 0

    def runner(item: CorrectionPipelineInput):
        nonlocal calls
        calls += 1
        entered.set()
        assert release.wait(timeout=1)
        return pipeline.run(item)

    binding = ReviewedCorrectionBinding("single-consumption", work, runner)
    app = make_correction_app(resolver=lambda _identity: binding)
    item = envelope("single-consumption", work)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        first = asyncio.create_task(
            client.post("/v1/reviewed-corrections/execute", files=multipart(item))
        )
        assert await asyncio.to_thread(entered.wait, 1)
        duplicate = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(item),
        )
        release.set()
        completed = await first

    assert completed.status_code == 200
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "reviewed_execution_already_consumed"
    assert calls == 1
    assert not binding.available


@pytest.mark.asyncio
async def test_edit_runner_failure_invokes_bounded_cleanup_before_response() -> None:
    work = edit_work("job-runner-failure")
    cleanup_calls: list[str] = []

    def broken_runner(_: CorrectionPipelineInput):
        raise RuntimeError("private physical failure")

    def cleanup() -> None:
        cleanup_calls.append("cleanup")

    binding = ReviewedCorrectionBinding(
        "execution-runner-failure",
        work,
        broken_runner,
        cleanup,
    )
    app = make_correction_app(resolver=lambda _identity: binding)
    item = edit_envelope("execution-runner-failure", work)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(item),
        )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "correction_execution_failed"
    assert "private physical failure" not in response.text
    assert cleanup_calls == ["cleanup"]
    assert not binding.available


@pytest.mark.asyncio
async def test_deadline_requests_cooperative_cancel_without_echoing_runner_error() -> None:
    work = edit_work("job-timeout")
    started = threading.Event()
    stop = threading.Event()
    exited = threading.Event()
    cleanup_calls: list[str] = []
    pipeline = no_op_pipeline([])

    def blocking_runner(item: CorrectionPipelineInput):
        started.set()
        try:
            if not stop.wait(0.5):
                raise RuntimeError("private runner details")
            return pipeline.run(item)
        finally:
            exited.set()

    def cleanup() -> None:
        cleanup_calls.append("cleanup")
        stop.set()

    binding = ReviewedCorrectionBinding(
        "execution-timeout",
        work,
        blocking_runner,
        cleanup,
    )
    app = make_correction_app(
        resolver=lambda _identity: binding,
        limits=make_correction_api_limits(cleanup_timeout_seconds=0.2),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(edit_envelope("execution-timeout", work, timeout=0.01)),
        )

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "correction_deadline_exceeded"
    assert "private runner details" not in response.text
    assert started.is_set() and exited.is_set()
    assert cleanup_calls == ["cleanup"]
    assert not binding.available


@pytest.mark.asyncio
async def test_client_cancellation_cleans_up_and_joins_runner_before_propagating() -> None:
    work = edit_work("job-cancelled")
    started = threading.Event()
    stop = threading.Event()
    exited = threading.Event()
    cleanup_calls: list[str] = []
    pipeline = no_op_pipeline([])

    def blocking_runner(item: CorrectionPipelineInput):
        started.set()
        try:
            if not stop.wait(0.5):
                raise RuntimeError("runner did not receive cancellation")
            return pipeline.run(item)
        finally:
            exited.set()

    def cleanup() -> None:
        cleanup_calls.append("cleanup")
        stop.set()

    binding = ReviewedCorrectionBinding(
        "execution-cancelled",
        work,
        blocking_runner,
        cleanup,
    )
    app = make_correction_app(
        resolver=lambda _identity: binding,
        limits=make_correction_api_limits(cleanup_timeout_seconds=0.2),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        pending = asyncio.create_task(
            client.post(
                "/v1/reviewed-corrections/execute",
                files=multipart(edit_envelope("execution-cancelled", work)),
            )
        )
        for _ in range(100):
            if started.is_set():
                break
            await asyncio.sleep(0.001)
        assert started.is_set()
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending

    assert exited.is_set()
    assert cleanup_calls == ["cleanup"]
    assert not binding.available


@pytest.mark.asyncio
async def test_unconfirmed_cleanup_is_redacted_and_disables_binding() -> None:
    work = edit_work("job-cleanup-failure")
    started = threading.Event()
    release = threading.Event()
    exited = threading.Event()
    cleanup_calls: list[str] = []

    def blocking_runner(_: CorrectionPipelineInput):
        started.set()
        try:
            release.wait(0.5)
            raise RuntimeError("private late failure")
        finally:
            exited.set()

    def ineffective_cleanup() -> None:
        cleanup_calls.append("cleanup")

    binding = ReviewedCorrectionBinding(
        "execution-cleanup-failure",
        work,
        blocking_runner,
        ineffective_cleanup,
    )
    app = make_correction_app(
        resolver=lambda _identity: binding,
        limits=make_correction_api_limits(cleanup_timeout_seconds=0.02),
    )
    item = edit_envelope("execution-cleanup-failure", work, timeout=0.01)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        failed = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(item),
        )
        unavailable = await client.post(
            "/v1/reviewed-corrections/execute",
            files=multipart(item),
        )

    assert started.is_set()
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "correction_cleanup_failed"
    assert "private late failure" not in failed.text
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "reviewed_execution_unavailable"
    assert cleanup_calls == ["cleanup"]
    assert not binding.available
    release.set()
    assert exited.wait(0.2)


@pytest.mark.asyncio
async def test_malformed_unknown_url_path_and_secret_fields_are_redacted() -> None:
    work = no_op_work("job-1")
    binding = ReviewedCorrectionBinding("execution-1", work, no_op_pipeline([]).run)
    app = make_correction_app(resolver=lambda _identity: binding)
    marker = "secret-value-and-private-url"
    payload = envelope("execution-1", work).model_dump(mode="json")
    payload["endpoint"] = f"https://example.test/{marker}"
    payload["output_path"] = f"../{marker}"
    payload["api_key"] = marker
    files = [
        ("metadata", ("metadata.json", json.dumps(payload), "application/json")),
        ("source", ("source.png", SOURCE, "image/png")),
    ]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        invalid = await client.post("/v1/reviewed-corrections/execute", files=files)
        malformed = await client.post(
            "/v1/reviewed-corrections/execute",
            files=[
                ("metadata", ("metadata.json", b"not-json", "application/json")),
                ("source", ("source.png", SOURCE, "image/png")),
            ],
        )

    assert invalid.status_code == malformed.status_code == 422
    assert marker not in invalid.text
    assert "endpoint" not in invalid.text and "output_path" not in invalid.text


@pytest.mark.asyncio
async def test_wrong_hash_unknown_execution_extra_part_and_oversize_fail_closed() -> None:
    work = no_op_work("job-1")
    app = make_correction_app(resolver=lambda _identity: None)
    item = envelope("unknown-execution", work)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        unknown = await client.post("/v1/reviewed-corrections/execute", files=multipart(item))
        wrong_hash = await client.post(
            "/v1/reviewed-corrections/execute", files=multipart(item, png() + b"changed")
        )
        extra = await client.post(
            "/v1/reviewed-corrections/execute",
            files=[*multipart(item), ("guide", ("guide.png", SOURCE, "image/png"))],
        )

    assert unknown.status_code == 404
    assert wrong_hash.status_code == extra.status_code == 422

    small_limits = make_correction_api_limits(
        max_metadata_bytes=32_768,
        max_image_bytes=len(SOURCE) - 1,
        max_total_body_bytes=65_536,
        max_image_pixels=100,
    )
    app = make_correction_app(resolver=lambda _identity: None, limits=small_limits)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        oversized = await client.post("/v1/reviewed-corrections/execute", files=multipart(item))
    assert oversized.status_code == 422


@pytest.mark.asyncio
async def test_json_validation_endpoint_redacts_pydantic_input_values() -> None:
    work = no_op_work("job-1")
    payload = envelope("execution-1", work).model_dump(mode="json")
    marker = "do-not-echo-this-secret"
    payload["credential"] = marker
    app = make_correction_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post("/v1/reviewed-corrections/validate", json=payload)
    assert response.status_code == 422
    assert marker not in response.text and "credential" not in response.text


@pytest.mark.parametrize(
    "seconds", [0.0, 4800.0, 86400.0, 86400.1, 1e18, float("nan"), float("inf")]
)
def test_correction_api_deadline_limit_has_no_source_ceiling(seconds: float) -> None:
    if math.isfinite(seconds) and seconds > 0:
        assert (
            make_correction_api_limits(max_deadline_seconds=seconds).max_deadline_seconds == seconds
        )
    else:
        with pytest.raises(ValueError, match="deadline limit"):
            make_correction_api_limits(max_deadline_seconds=seconds)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("limit", "seconds", "status", "error"),
    [
        (None, 3600.0, 200, None),
        (None, 3600.1, 422, "execution_deadline_exceeds_api_policy"),
        (4800.0, 4800.0, 200, None),
        (4800.0, 4800.1, 422, "execution_deadline_exceeds_api_policy"),
        (86400.0, 86400.0, 200, None),
        (86400.0, 86400.1, 422, "execution_deadline_exceeds_api_policy"),
        (1e18, 1e17, 200, None),
        (1e18, 1e18 * 2, 422, "execution_deadline_exceeds_api_policy"),
    ],
)
async def test_reviewed_request_deadline_boundary(
    limit: float | None, seconds: float, status: int, error: str | None
) -> None:
    """ASGI contract evidence; no inference or wall-clock deadline wait."""

    work = no_op_work("job-deadline-boundary")
    heavy_calls: list[str] = []
    pipeline = no_op_pipeline(heavy_calls)
    binding = ReviewedCorrectionBinding("execution-deadline-boundary", work, pipeline.run)
    resolved: list[str] = []

    def resolve(identity: str) -> ReviewedCorrectionBinding:
        resolved.append(identity)
        return binding

    limits = (
        make_correction_api_limits()
        if limit is None
        else make_correction_api_limits(max_deadline_seconds=limit)
    )
    if limit is None:
        assert limits.max_deadline_seconds == 3600.0
    app = make_correction_app(resolver=resolve, limits=limits)
    # Deliberately bypass local model validation so invalid input reaches HTTP parsing.
    item = envelope("execution-deadline-boundary", work).model_copy(
        update={"timeout_seconds": seconds}
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        schema = await client.get("/v1/schemas/reviewed-correction")
        validation = await client.post(
            "/v1/reviewed-corrections/validate", json=item.model_dump(mode="json")
        )
        response = await client.post("/v1/reviewed-corrections/execute", files=multipart(item))
    assert schema.status_code == 200
    # The envelope has a floor only; the deployment's API deadline limit is the ceiling.
    published = schema.json()["execution_envelope"]["properties"]["timeout_seconds"]
    assert "maximum" not in published and "exclusiveMaximum" not in published
    generated = ReviewedCorrectionExecutionEnvelope.model_json_schema()["properties"]
    assert "maximum" not in generated["timeout_seconds"]
    assert validation.status_code == 200
    assert response.status_code == status
    assert resolved == ([binding.execution_id] if status == 200 else [])
    assert not heavy_calls
    if error is not None:
        assert response.json()["error"]["code"] == error
    else:
        assert response.json()["status"] == "no_op"


@given(st.floats())
@example(4800.0)
@example(86400.0)
@example(86400.1)
def test_reviewed_timeout_accepts_every_finite_positive_value(seconds: float) -> None:
    """Generated schema invariant: a floor and a finite guard, the deployment owns the ceiling."""

    payload = envelope("execution-bound", no_op_work("job-bound")).model_dump(mode="python")
    payload["timeout_seconds"] = seconds
    if math.isfinite(seconds) and seconds > 0:
        assert (
            ReviewedCorrectionExecutionEnvelope.model_validate(payload).timeout_seconds == seconds
        )
    else:
        with pytest.raises(ValidationError):
            ReviewedCorrectionExecutionEnvelope.model_validate(payload)
