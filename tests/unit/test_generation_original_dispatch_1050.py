"""Decision 1050 through real planner and orchestration code with labelled transport doubles.

A1: a bound payload refusal of the local planner; A3: a local planner that returned no reply or
overran its planning stage; A2: the existing merged fallback, pinned. Every generator, Qwen
client and Claude reply here is a labelled double; nothing is live evidence.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast, get_args

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import StoreTransferWindowError
from image_correction.claude_capabilities import (
    ClaudePreDispatchError,
    ClaudeRefusalCode,
    ClaudeRefusalStage,
)
from image_correction.config import GenerationPipelineSettings, load_runtime_settings
from image_correction.generation_jobs import GenerationJobState as State
from image_correction.generation_pipeline import (
    LOCAL_PLANNER_PAYLOAD_REJECTED,
    PLANNER_UNAVAILABLE,
    GenerationPipelineService,
)
from image_correction.generation_pipeline_runtime import (
    GeneratorClients,
    ProductionGenerationStages,
)
from image_correction.generation_planning import (
    MAX_EVIDENCE_ATTEMPTS,
    authenticated_payload_rejection,
    local_payload_rejection,
    local_planner_overrun_admissible,
    local_planner_unavailable,
    plan_generation_prompt,
)
from image_correction.generation_references import MERGED_VLM_UNAVAILABLE
from image_correction.generation_registry import GeminiGeneratorSettings
from image_correction.generation_retrieval import original_prompt_envelope
from image_correction.likeness_block import LIKENESS_UNVERIFIED_CODE
from image_correction.merged_vlm_generation import MergedGenerationStep
from image_correction.qwen_client import AsyncQwenClient, OwnedRawResponse, QwenClientError
from image_correction.qwen_requirement_provider import QwenRequirementPlannerProvider
from image_correction.qwen_service import QwenServiceError
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    LedgerDiagnostic,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementLedger,
)
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerDeploymentMode,
    PlannerLocalReplyBinding,
    PlannerProviderCompletion,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    RequirementPlannerService,
)
from image_correction.requirement_runtime import qwen_artifact_identity
from tests.config_factories import gemini_generator_payload
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.generation_acceptance_doubles import ScriptedTransport, real_verifier
from tests.unit.generation_budget_doubles import word_budget_factory
from tests.unit.generation_pipeline_doubles import GENERATOR, build_store, pipeline_settings
from tests.unit.merged_vlm_service_doubles import FAST, TransportDouble, fast_planning, service_for
from tests.unit.test_generation_planner_rejection_dispatch import (
    ACTOR,
    HAIKU,
    PROMPT,
    CorrectionMustNotRun,
    RecordingGenerator,
    allow_batch,
    allow_references,
    schema_rejection,
    submit,
    text_checker,
)
from tests.unit.test_generation_retrieval import PLANNER

ROOT = Path(__file__).resolve().parents[2]
ARTIFACT = "ab" * 32
OTHER_ARTIFACT = "cd" * 32
REVISION = "0" * 40
EXTERNAL = PlannerProviderDescriptor(
    provider_id=LOCAL_PLANNER_PROVIDER_ID,
    provider_kind=PlannerProviderKind.LOCAL,
    model_id="qwen35-2b",
    runtime_revision=REVISION,
    deployment_mode=PlannerDeploymentMode.EXTERNAL,
    production_eligible=True,
    structured_repair=False,
    cloud_first=False,
    local_runtime=True,
    endpoint="https://qwen.invalid/v1",
    credential_ref="qwen-service-key",
)
MANAGED = EXTERNAL.model_copy(
    update={
        "deployment_mode": PlannerDeploymentMode.MANAGED_LOCAL,
        "endpoint": None,
        "credential_ref": None,
    }
)
# A reply the planner payload model refuses (fields missing), and one that is not JSON at all.
REFUSED_PAYLOAD = "{}"
NOT_JSON = "not json"


class QwenDouble:
    """Labelled Qwen client double: one scripted reply or failure per call."""

    def __init__(self, script: list[Any], *, model_identity: str | None = "qwen35-2b") -> None:
        self.script = list(script)
        self.model_identity = model_identity
        self.calls = 0

    async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
        self.calls += 1
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if step == "block":
            await asyncio.Future[None]()
        if isinstance(step, BaseException):
            raise step
        return owned(step, kwargs, model_identity=self.model_identity)


def owned(
    content: str, kwargs: dict[str, Any] | None = None, *, model_identity: str | None = "qwen35-2b"
) -> OwnedRawResponse:
    kwargs = kwargs or {"owner_run_id": "fixture", "stage": "requirement_normal"}
    return OwnedRawResponse(
        owner_run_id=kwargs["owner_run_id"],
        stage=kwargs["stage"],
        content=content,
        sha256=hashlib.sha256(content.encode()).hexdigest(),
        utf8_bytes=len(content.encode()),
        response_id="fixture-response",
        model="qwen35-2b",
        finish_reason="stop",
        model_identity=model_identity,
    )


def qwen_provider(
    client: QwenDouble,
    *,
    descriptor: PlannerProviderDescriptor = EXTERNAL,
    artifact: str | None = ARTIFACT,
    close_error: BaseException | None = None,
    close_after_failure: bool = False,
) -> QwenRequirementPlannerProvider:
    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        # Labelled lease-close failure (a managed stop or reap error, or the client-close
        # deadline of qwen_client.py:2068-2076): after a returned body, and with
        # ``close_after_failure`` also replacing a body failure, as the lease's ``finally`` does.
        try:
            yield cast(AsyncQwenClient, client)
        except Exception:
            if close_error is not None and close_after_failure:
                raise close_error from None
            raise
        if close_error is not None:
            raise close_error

    return QwenRequirementPlannerProvider(
        descriptor=descriptor,
        client_context=context,
        request_timeout_seconds=30.0,
        local_reply_artifact_sha256=artifact,
    )


class ScriptedLocal:
    """Labelled provider double with any descriptor: scripted completions or failures."""

    def __init__(
        self,
        descriptor: PlannerProviderDescriptor,
        script: list[Any],
        *,
        artifact: str | None = None,
    ) -> None:
        self.descriptor = descriptor
        self.script = list(script)
        self.local_reply_artifact_sha256 = artifact

    async def complete(self, **_kwargs: Any) -> PlannerProviderCompletion:
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if step == "block":
            await asyncio.Future[None]()
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, PlannerProviderCompletion):
            return step
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=step,
            sha256=hashlib.sha256(step.encode()).hexdigest(),
        )


def keys(*, a1: bool = False, a3: bool = False, base: GenerationPipelineSettings | None = None):
    return (base or pipeline_settings()).model_copy(
        update={
            "dispatch_original_on_local_planner_schema_rejection": a1,
            "dispatch_original_on_planner_unavailable": a3,
        }
    )


def local_pipeline(
    tmp_path: Path,
    generator: RecordingGenerator,
    provider: Any,
    *,
    settings: GenerationPipelineSettings,
    local_attempts: int = 1,
    resume: bool = False,
    transfer_window_check: Any = None,
    **service_kwargs: Any,
) -> GenerationPipelineService:
    planner = RequirementPlannerService(
        primary=provider,
        max_concurrency=1,
        max_queue_size=1,
        timeout_seconds=30,
        cleanup_timeout_seconds=1,
        max_response_bytes=4096,
        include_source_image=False,
        max_attempts=2,
        local_attempts=local_attempts,
        primary_repair_attempts=0,
        order_check_timeout_seconds=None,
        language_fields_mode="off",
    )

    def would_contact_knowledge() -> Any:
        pytest.fail("generation queried knowledge without a planner")

    stages = ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER.model_copy(
            update={"planner_provider_id": provider.descriptor.provider_id}
        ),
        planner=planner,
        enhancer=None,
        clients=lambda _: GeneratorClients(generator, None),  # type: ignore[arg-type]
        retrieval_client_factory=would_contact_knowledge,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        cloud_authorized=True,
        transfer_window_check=transfer_window_check,
    )
    generator.identity = dict(stages.limits(GENERATOR).identity)
    return GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path, interruption_policy="resume" if resume else "fail"),
        stages=stages,
        config_sha256="c" * 64,
        **service_kwargs,
    )


def short_planning(settings: GenerationPipelineSettings) -> GenerationPipelineSettings:
    deadlines = settings.deadlines.model_copy(update={"planning_seconds": 1})
    return settings.model_copy(update={"deadlines": deadlines})


async def run_job(service: GenerationPipelineService, **values: Any) -> Any:
    job_id = await submit(service, **values)
    await service.wait_idle()
    return await service.get(ACTOR, job_id)


def assert_dispatched_once(job: Any, generator: RecordingGenerator, reason: str) -> None:
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert job.reason_code == reason
    assert job.record["result"]["passed"] is False
    assert job.record["deliverable"]["label"] == "unverified"
    assert len(generator.calls) == 1
    prompt, fields = generator.calls[0]
    assert prompt.encode() == PROMPT.encode() and fields["n"] == 1
    assert job.record["original_prompt_sha256"] == hashlib.sha256(PROMPT.encode()).hexdigest()
    assert job.record["retrieval"] == {"status": "skipped", "reason": reason}
    assert reason in job.record["caps"]


# ----------------------------------------------------------------------------- A1


@pytest.mark.asyncio
@pytest.mark.parametrize("attempts", [1, 2])
async def test_a1_bound_local_rejection_dispatches_original_once(
    tmp_path: Path, attempts: int
) -> None:
    generator = RecordingGenerator()
    client = QwenDouble([REFUSED_PAYLOAD])
    service = local_pipeline(
        tmp_path,
        generator,
        qwen_provider(client),
        settings=keys(a1=True),
        local_attempts=attempts,
    )
    try:
        job = await run_job(service)
        assert_dispatched_once(job, generator, LOCAL_PLANNER_PAYLOAD_REJECTED)
        assert client.calls == attempts
        assert job.record["original_prompt_dispatch"] == {
            "reason": LOCAL_PLANNER_PAYLOAD_REJECTED,
            "cause": "payload_validation",
            "route": "standalone_local",
            "proof": "local_digest",
            "transport_attempts": 1,
        }
        evidence = job.record["failure_evidence"]["attempts"]
        assert [item["attempt"] for item in evidence] == ["normal", "repair"][:attempts]
        for item in evidence:
            assert item["outcome"] == "schema_failure"
            assert item["schema_error_category"] == "payload_validation"
            assert item["local_reply_bound"] is True
            assert item["artifact_identity_sha256"] == ARTIFACT
            assert item["runtime_revision"] == REVISION
            assert "response_identity_verified" not in item
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "gate",
    [
        "key-off",
        "managed-local",
        "no-model-identity",
        "other-model-identity",
        "no-artifact",
        "alias-mismatch",
        "json-structure",
        "mixed-chain",
        "claude-with-a1-key",
    ],
)
async def test_a1_unproven_route_sends_nothing(tmp_path: Path, gate: str) -> None:
    generator = RecordingGenerator()
    script: list[Any] = [REFUSED_PAYLOAD]
    descriptor = EXTERNAL
    artifact: str | None = ARTIFACT
    identity: str | None = "qwen35-2b"
    attempts = 1
    if gate == "managed-local":
        descriptor = MANAGED
    elif gate == "no-model-identity":
        identity = None
    elif gate == "other-model-identity":
        identity = "another-model"
    elif gate == "no-artifact":
        artifact = None
    elif gate == "alias-mismatch":
        script = [
            QwenClientError(
                "model_mismatch", "labelled alias mismatch", raw_responses=(owned("{}"),)
            )
        ]
    elif gate == "json-structure":
        script = [NOT_JSON]
    elif gate == "mixed-chain":
        script = [REFUSED_PAYLOAD, QwenClientError("service_unavailable", "labelled outage")]
        attempts = 2
    provider: Any = qwen_provider(
        QwenDouble(script, model_identity=identity), descriptor=descriptor, artifact=artifact
    )
    if gate == "claude-with-a1-key":
        provider = ScriptedLocal(HAIKU, [schema_rejection()])
    settings = keys(a1=gate != "key-off", a3=gate == "mixed-chain")
    if gate == "claude-with-a1-key":
        settings = settings.model_copy(
            update={"dispatch_original_on_planner_schema_rejection": False}
        )
    service = local_pipeline(
        tmp_path, generator, provider, settings=settings, local_attempts=attempts
    )
    try:
        job = await run_job(service)
        assert job.state is State.FAILED and job.reason_code == "planner_identity_missing"
        assert not generator.calls and job.record.get("deliverable") is None
        assert "original_prompt_dispatch" not in job.record
    finally:
        await service.aclose()


# ----------------------------------------------------------------------------- A3


def unavailable(failure: str) -> BaseException:
    if failure == "service_unavailable":
        return QwenClientError("service_unavailable", "labelled outage")
    if failure == "deadline":
        return QwenClientError("deadline_exceeded", "labelled deadline")
    assert failure == "service_error"
    return QwenServiceError("labelled launcher failure")


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["service_unavailable", "deadline", "service_error"])
@pytest.mark.parametrize("descriptor", [MANAGED, EXTERNAL], ids=["managed", "external"])
async def test_a3_reply_less_local_failure_dispatches_original_once(
    tmp_path: Path, failure: str, descriptor: PlannerProviderDescriptor
) -> None:
    generator = RecordingGenerator()
    client = QwenDouble([unavailable(failure)])
    service = local_pipeline(
        tmp_path,
        generator,
        qwen_provider(client, descriptor=descriptor),
        settings=keys(a3=True),
        local_attempts=2,
    )
    try:
        job = await run_job(service)
        assert_dispatched_once(job, generator, PLANNER_UNAVAILABLE)
        assert job.record["original_prompt_dispatch"] == {
            "reason": PLANNER_UNAVAILABLE,
            "cause": "planner_attempts_failed",
            "route": "standalone_local",
            "proof": "none_no_reply",
            "transport_attempts": 1,
        }
        evidence = job.record["failure_evidence"]["attempts"]
        assert all(item["response_sha256"] is None for item in evidence)
        # A reply-less response failure is re-evaluated once; the other failures are final.
        assert len(evidence) == (2 if failure == "service_unavailable" else 1)
        if failure == "service_unavailable":
            assert [item["attempt"] for item in evidence] == ["normal", "reevaluation"]
    finally:
        await service.aclose()


def failing_local(error: PlannerProviderError) -> ScriptedLocal:
    return ScriptedLocal(MANAGED, [error])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "gate",
    [
        "key-off",
        "reply-received",
        "rate-limited",
        "safety",
        "pre-dispatch-refusal",
        "provider-detail",
        "claude-provider-failure",
        "cloud-provider-failure",
        "local-payload-refusal",
        "request-side-code",
        "evidence-write-failed",
        "close-deadline-after-reply",
        "close-service-error-after-reply",
    ],
)
async def test_a3_other_failures_stay_stopped(tmp_path: Path, gate: str) -> None:
    generator = RecordingGenerator()
    provider: Any
    # Review F2: OTHER_QWEN_FAILURE collapses request-side refusals and failures after a reply;
    # a lease close that fails after the reply returned is recorded as one too.
    collapsed = {
        "request-side-code": QwenClientError("image_read_failed", "labelled request-side"),
        "evidence-write-failed": QwenClientError("evidence_write_failed", "labelled post-reply"),
    }
    closing = {
        "close-deadline-after-reply": QwenClientError("deadline_exceeded", "labelled close"),
        "close-service-error-after-reply": QwenServiceError("labelled stop failure"),
    }
    if gate in collapsed:
        provider = qwen_provider(QwenDouble([collapsed[gate]]), descriptor=MANAGED)
    elif gate in closing:
        provider = qwen_provider(
            QwenDouble([REFUSED_PAYLOAD]), descriptor=MANAGED, close_error=closing[gate]
        )
    elif gate == "key-off":
        provider = qwen_provider(QwenDouble([unavailable("service_unavailable")]))
    elif gate == "reply-received":
        provider = qwen_provider(
            QwenDouble(
                [QwenClientError("truncated_response", "labelled", raw_responses=(owned("{"),))]
            )
        )
    elif gate == "rate-limited":
        provider = failing_local(PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED))
    elif gate == "safety":
        provider = failing_local(PlannerProviderError(PlannerAttemptOutcome.SAFETY_BLOCKED))
    elif gate == "pre-dispatch-refusal":
        provider = failing_local(
            PlannerProviderError(
                PlannerAttemptOutcome.PROVIDER_FAILURE,
                request_sent=False,
                pre_dispatch=ClaudePreDispatchError(
                    "request_admission", "named_edit_binding_refused"
                ),
            )
        )
    elif gate == "provider-detail":
        provider = failing_local(
            PlannerProviderError(
                PlannerAttemptOutcome.PROVIDER_FAILURE, provider_detail="APIStatusError:529"
            )
        )
    elif gate == "claude-provider-failure":
        provider = ScriptedLocal(
            HAIKU,
            [
                PlannerProviderError(
                    PlannerAttemptOutcome.PROVIDER_FAILURE,
                    provider_detail="ClaudeBudgetExhaustedError",
                )
            ],
        )
    elif gate == "cloud-provider-failure":
        cloud = HAIKU.model_copy(update={"provider_kind": PlannerProviderKind.GEMINI})
        provider = ScriptedLocal(
            cloud, [PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)]
        )
    else:
        provider = qwen_provider(QwenDouble([REFUSED_PAYLOAD]), descriptor=MANAGED)
    service = local_pipeline(
        tmp_path, generator, provider, settings=keys(a1=True, a3=gate != "key-off")
    )
    try:
        job = await run_job(service)
        # Decision 1083: a provider's safety refusal stops under its own name.
        expected = "planner_safety_blocked" if gate == "safety" else "planner_identity_missing"
        assert job.state is State.FAILED and job.reason_code == expected
        assert not generator.calls and "original_prompt_dispatch" not in job.record
        if gate in collapsed or gate in closing:
            evidence = job.record["failure_evidence"]["attempts"]
            assert [(item["outcome"], item.get("qwen_failure_code")) for item in evidence] == [
                ("provider_failure", "other_qwen_failure")
            ]
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("close", ["deadline", "service-error"])
async def test_a3_pre_reply_failure_is_not_relabelled_by_the_close(
    tmp_path: Path, close: str
) -> None:
    # The reply tracker marks only a returned request: a request that failed before any reply
    # stays reply-less even when the failing lease close replaces its error.
    generator = RecordingGenerator()
    close_error: BaseException = (
        QwenClientError("deadline_exceeded", "labelled close")
        if close == "deadline"
        else QwenServiceError("labelled stop failure")
    )
    provider = qwen_provider(
        QwenDouble([unavailable("service_unavailable")]),
        descriptor=MANAGED,
        close_error=close_error,
        close_after_failure=True,
    )
    service = local_pipeline(tmp_path, generator, provider, settings=keys(a3=True))
    try:
        job = await run_job(service)
        assert_dispatched_once(job, generator, PLANNER_UNAVAILABLE)
        evidence = job.record["failure_evidence"]["attempts"]
        expected = "deadline_exceeded" if close == "deadline" else "provider_failure"
        assert [(item["outcome"], item.get("qwen_failure_code")) for item in evidence] == [
            (expected, None)
        ]
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_a3_keeps_busy_planner_stopped(tmp_path: Path) -> None:
    generator = RecordingGenerator()
    provider = ScriptedLocal(MANAGED, [PlannerBusyError("labelled backpressure")])
    service = local_pipeline(tmp_path, generator, provider, settings=keys(a1=True, a3=True))
    try:
        job = await run_job(service)
        assert job.state is State.FAILED and job.reason_code == "planner_busy"
        assert not generator.calls
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["local", "cloud", "key-off"])
async def test_a3_planning_overrun_admits_only_a_local_planner(tmp_path: Path, route: str) -> None:
    generator = RecordingGenerator()
    provider: Any = (
        ScriptedLocal(HAIKU, ["block"])
        if route == "cloud"
        else qwen_provider(QwenDouble(["block"]), descriptor=MANAGED)
    )
    settings = short_planning(keys(a3=route != "key-off"))
    service = local_pipeline(tmp_path, generator, provider, settings=settings)
    try:
        job = await run_job(service)
        if route == "local":
            assert_dispatched_once(job, generator, PLANNER_UNAVAILABLE)
            assert job.record["original_prompt_dispatch"] == {
                "reason": PLANNER_UNAVAILABLE,
                "cause": "planning_timeout",
                "route": "standalone_local",
                "proof": "none_planner_interrupted",
                "transport_attempts": 1,
            }
            assert "failure_evidence" not in job.record
        else:
            assert job.state is State.FAILED and job.reason_code == "planning_timeout"
            assert not generator.calls and "original_prompt_dispatch" not in job.record
        # The in-flight marker is consumed or released with the job.
        assert service._stages._planner_calls_in_flight == set()  # type: ignore[attr-defined]
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["late-window-refusal", "slow-window-check", "after-reply"])
@pytest.mark.parametrize("descriptor", [MANAGED, EXTERNAL], ids=["managed", "external"])
async def test_a3_overrun_outside_the_planner_call_stays_planning_timeout(
    tmp_path: Path, case: str, descriptor: PlannerProviderDescriptor
) -> None:
    # Review F1: the planning stage also runs the transfer-window check before the planner and
    # the readers and judges after it; their overrun is never "planner unavailable".
    generator = RecordingGenerator()
    client = QwenDouble([REFUSED_PAYLOAD])

    def window_check() -> None:
        time.sleep(1.6)
        if case == "late-window-refusal":
            raise StoreTransferWindowError("claude_ledger_transfer_window_closed")

    service = local_pipeline(
        tmp_path,
        generator,
        qwen_provider(client, descriptor=descriptor),
        settings=short_planning(keys(a3=True)),
        transfer_window_check=None if case == "after-reply" else window_check,
    )
    stages = service._stages  # type: ignore[attr-defined]
    if case == "after-reply":

        async def blocking_reader(_context: Any, _ledger: Any) -> None:
            # Stands in for any later reader or judge of the same stage.
            await asyncio.Future[None]()

        # The planner returned a refused reply (A1 off), so only a later step can overrun.
        stages._read_image_numbers = blocking_reader
    try:
        job = await run_job(service)
        assert job.state is State.FAILED and job.reason_code == "planning_timeout"
        assert not generator.calls and "original_prompt_dispatch" not in job.record
        assert client.calls == (1 if case == "after-reply" else 0)
        assert stages._planner_calls_in_flight == set()
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_a3_cancelled_planner_marker_is_released(tmp_path: Path) -> None:
    # A job cancelled while its planner call is in flight leaves the marker set; ``release``
    # drops it with the job's other memory, so no later overrun check can read it.
    generator = RecordingGenerator()
    client = QwenDouble(["block"])
    service = local_pipeline(
        tmp_path,
        generator,
        qwen_provider(client, descriptor=MANAGED),
        settings=keys(a3=True),
    )
    stages = service._stages  # type: ignore[attr-defined]
    try:
        job_id = await submit(service)
        for _ in range(200):
            if client.calls:
                break
            await asyncio.sleep(0.01)
        assert client.calls == 1
        assert stages._planner_calls_in_flight == {job_id}
        await service.cancel(ACTOR, job_id)
        await service.wait_idle()
        job = await service.get(ACTOR, job_id)
        assert job.state is State.CANCELLED and not generator.calls
        assert stages._planner_calls_in_flight == set()
        assert stages.planner_overrun_admits_original(job_id) is False
    finally:
        await service.aclose()


def test_overrun_admission_is_refused_on_the_merged_route() -> None:
    step = MergedGenerationStep(
        service=service_for(
            TransportDouble(default=MergedVlmDouble.outage()), planning=fast_planning(), **FAST
        ),
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )
    settings = keys(a3=True)
    stages = ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER,
        planner=object(),  # type: ignore[arg-type]
        enhancer=None,
        clients=lambda _: GeneratorClients(RecordingGenerator(), None),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        merged=step,
    )
    # Even a marked job is refused on the merged route (the marker is never set there).
    stages._planner_calls_in_flight.add("job")
    assert stages.planner_overrun_admits_original("job") is False
    assert stages._planner_calls_in_flight == set()
    assert local_planner_overrun_admissible(MANAGED) and local_planner_overrun_admissible(EXTERNAL)
    assert not local_planner_overrun_admissible(HAIKU)


# ----------------------------------------------------------------------------- kept stops


ROUTES = ("a1", "a3", "overrun")


def route_pipeline(
    tmp_path: Path,
    route: str,
    generator: RecordingGenerator,
    settings: GenerationPipelineSettings,
    **kwargs: Any,
) -> GenerationPipelineService:
    if route == "a1":
        provider = qwen_provider(QwenDouble([REFUSED_PAYLOAD]))
        settings = keys(a1=True, base=settings)
    elif route == "a3":
        provider = qwen_provider(QwenDouble([unavailable("service_error")]), descriptor=MANAGED)
        settings = keys(a3=True, base=settings)
    else:
        provider = qwen_provider(QwenDouble(["block"]), descriptor=MANAGED)
        settings = short_planning(keys(a3=True, base=settings))
    return local_pipeline(tmp_path, generator, provider, settings=settings, **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    "gate",
    [
        "explicit-text",
        "profile-text",
        "expected-text",
        "input-image",
        "references",
        "canvas",
        "enhancement",
        "likeness",
        "batch",
    ],
)
async def test_kept_request_and_profile_stops_send_nothing(
    tmp_path: Path, route: str, gate: str
) -> None:
    from image_correction.generation_pipeline import RequestImage
    from tests.unit.generation_acceptance_doubles import png_bytes

    generator = RecordingGenerator()
    settings = allow_batch(pipeline_settings(), 1)
    request: dict[str, Any] = {}
    checker = None
    if gate in {"explicit-text", "profile-text", "expected-text"}:
        checker = text_checker("strict" if gate == "profile-text" else "lenient")
        if gate == "explicit-text":
            request["text_check"] = "strict"
        elif gate == "expected-text":
            request.update(text_check="lenient", expected_text=("lantern",))
        reason = "text_check_needs_planner"
    elif gate in {"input-image", "references"}:
        image = png_bytes("blue", (8, 8))
        declared = RequestImage(hashlib.sha256(image).hexdigest(), "image/png")
        if gate == "input-image":
            assert settings.correction is not None
            correction = settings.correction.model_copy(update={"mode": "after_generation"})
            settings = settings.model_copy(update={"correction": correction})
            request["input_image"] = declared
        else:
            settings = allow_references(settings)
            request["user_references"] = (declared,)
        request["images"] = (image,)
        reason = "request_images_need_planner"
    elif gate == "canvas":
        assert settings.request_images is not None
        request_images = settings.request_images.model_copy(update={"reference_as_canvas": "on"})
        settings = settings.model_copy(update={"request_images": request_images})
        reason = "reference_canvas_needs_planner"
    elif gate == "enhancement":
        enhancement = settings.enhancement.model_copy(update={"mode": "caller_supplied"})
        settings = settings.model_copy(update={"enhancement": enhancement})
        request["enhanced_prompt"] = "An enhanced description of the lantern"
        reason = "caller_enhancement_needs_planner"
    elif gate == "likeness":
        likeness = settings.likeness.model_copy(update={"block_named_persons": True})
        settings = settings.model_copy(update={"likeness": likeness})
        reason = LIKENESS_UNVERIFIED_CODE
    else:
        request["n"] = 2
        reason = "original_prompt_requires_single_dispatch"
    service = route_pipeline(
        tmp_path,
        route,
        generator,
        settings,
        text_checker=checker,
        corrector=CorrectionMustNotRun() if gate == "input-image" else None,
    )
    try:
        job = await run_job(service, **request)
        assert job.state is State.FAILED, job.record
        assert job.reason_code == reason
        assert not generator.calls and job.record.get("deliverable") is None
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES)
async def test_hosted_generator_with_internal_retries_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    settings = pipeline_settings()
    hosted = GeminiGeneratorSettings.model_validate(
        gemini_generator_payload(max_transport_attempts=2)
    )
    settings = settings.model_copy(update={"generators": {**settings.generators, "gemini": hosted}})

    async def remaining_calls(_stages: ProductionGenerationStages, _generator_id: str) -> int:
        return 2

    async def unexpected_cloud_send(*_args: Any, **_kwargs: Any) -> None:
        pytest.fail("generation reached a hosted transport with internal retries")

    monkeypatch.setattr(ProductionGenerationStages, "remaining_cloud_calls", remaining_calls)
    monkeypatch.setattr(ProductionGenerationStages, "_generate_hosted", unexpected_cloud_send)
    generator = RecordingGenerator()
    service = route_pipeline(tmp_path, route, generator, settings)
    try:
        job = await run_job(service, generator_id="gemini")
        assert job.reason_code == "original_prompt_requires_single_dispatch"
        assert not generator.calls
    finally:
        await service.aclose()


# ----------------------------------------------------------------------------- quantity, lifecycle


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES)
async def test_busy_generator_is_not_retried_and_the_record_names_the_route(
    tmp_path: Path, route: str
) -> None:
    generator = RecordingGenerator(busy=True)
    base = pipeline_settings()
    admission = base.admission.model_copy(update={"generator_busy_retries": 3})
    service = route_pipeline(
        tmp_path, route, generator, base.model_copy(update={"admission": admission})
    )
    try:
        job = await run_job(service)
        assert job.state is State.FAILED and job.reason_code == "generator_busy"
        assert len(generator.calls) == 1
        # The incident path writes the route's own reason, not the decision-1040 one.
        dispatch = job.record["original_prompt_dispatch"]
        assert dispatch["transport_attempts"] == 1
        assert dispatch["reason"] == (
            LOCAL_PLANNER_PAYLOAD_REJECTED if route == "a1" else PLANNER_UNAVAILABLE
        )
        assert (
            dispatch["cause"]
            == {
                "a1": "payload_validation",
                "a3": "planner_attempts_failed",
                "overrun": "planning_timeout",
            }[route]
        )
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES)
async def test_restart_never_redispatches(tmp_path: Path, route: str) -> None:
    generator = RecordingGenerator(block=True)
    service = route_pipeline(tmp_path, route, generator, pipeline_settings(), resume=True)
    try:
        job_id = await submit(service)
        await asyncio.wait_for(generator.started.wait(), timeout=30)
    finally:
        await service.aclose()

    new_generator = RecordingGenerator()
    resumed = route_pipeline(tmp_path, route, new_generator, pipeline_settings(), resume=True)
    try:
        await resumed.start()
        await resumed.wait_idle()
        job = await resumed.get(ACTOR, job_id)
        assert job.state is State.FAILED
        assert job.reason_code == "resume_original_prompt_dispatch_interrupted"
        assert len(generator.calls) == 1 and not new_generator.calls
    finally:
        await resumed.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("stop", ["cancel", "deadline"])
async def test_stop_before_dispatch_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, stop: str
) -> None:
    generator = RecordingGenerator()
    clock = [0.0]
    ready = asyncio.Event()
    advance = asyncio.Event()
    service = route_pipeline(
        tmp_path, route, generator, pipeline_settings(), monotonic=lambda: clock[0]
    )
    calculate_size = service._decide_output_size

    async def wait_for_stop(*args: Any) -> None:
        await calculate_size(*args)
        ready.set()
        await advance.wait()

    monkeypatch.setattr(service, "_decide_output_size", wait_for_stop)
    try:
        job_id = await submit(service)
        await asyncio.wait_for(ready.wait(), timeout=30)
        if stop == "cancel":
            await service.cancel(ACTOR, job_id)
        else:
            clock[0] += 10_000
        advance.set()
        await service.wait_idle()
        job = await service.get(ACTOR, job_id)
        assert job.state is (State.CANCELLED if stop == "cancel" else State.TIMED_OUT)
        assert not generator.calls and job.record.get("deliverable") is None
    finally:
        advance.set()
        await service.aclose()


# ----------------------------------------------------------------------------- A2 merged pin


@pytest.mark.asyncio
@pytest.mark.parametrize("switches", [False, True])
async def test_merged_outage_sends_the_plain_prompt_once_unverified(
    tmp_path: Path, switches: bool
) -> None:
    """A2: the existing merged fallback (no switch): plain prompt, once, never a pass."""

    generator = RecordingGenerator()
    settings = keys(a1=switches, a3=switches)
    step = MergedGenerationStep(
        service=service_for(
            TransportDouble(default=MergedVlmDouble.outage()), planning=fast_planning(), **FAST
        ),
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )
    stages = ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER,
        planner=object(),  # type: ignore[arg-type]
        enhancer=None,
        clients=lambda _: GeneratorClients(generator, None),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        merged=step,
    )
    generator.identity = dict(stages.limits(GENERATOR).identity)
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path, interruption_policy="fail"),
        stages=stages,
        config_sha256="c" * 64,
    )
    try:
        job = await run_job(service)
        assert job.state is State.COMPLETED_UNVERIFIED, job.record
        assert job.record["result"]["passed"] is False
        assert len(generator.calls) == 1 and generator.calls[0][0] == PROMPT
        assert "ledger_untrusted" in job.record["caps"]
        assert job.record["merged_vlm"]["status"] == "unavailable"
        # The untrusted merged ledger skips the prompt stage: the plain prompt is sent as is.
        assert job.record["prompt"]["lineage"] == {"skipped": "ledger_untrusted"}
        assert job.record["merged_vlm"]["failure"] == "provider_failure"
        assert (
            job.reason_code != MERGED_VLM_UNAVAILABLE
            or "merged_vlm_unavailable" in job.record["caps"]
        )
        assert "original_prompt_dispatch" not in job.record
    finally:
        await service.aclose()


# ----------------------------------------------------------------------------- configuration


KEYS = (
    "dispatch_original_on_local_planner_schema_rejection",
    "dispatch_original_on_planner_unavailable",
)


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("bad_value", [None, "true", 1, "false", 0])
def test_configuration_refuses_non_boolean_values(key: str, bad_value: object) -> None:
    payload = pipeline_settings().model_dump(mode="python")
    payload[key] = bad_value
    with pytest.raises(ValidationError, match=key):
        GenerationPipelineSettings.model_validate(payload)


@pytest.mark.parametrize("key", KEYS)
def test_configuration_refuses_a_missing_switch(key: str) -> None:
    payload = pipeline_settings().model_dump(mode="python")
    del payload[key]
    with pytest.raises(ValidationError, match="must declare every section explicitly"):
        GenerationPipelineSettings.model_validate(payload)


@pytest.mark.parametrize("key", KEYS)
def test_configuration_accepts_the_override(key: str) -> None:
    payload = pipeline_settings().model_dump(mode="python")
    assert payload[key] is False
    payload[key] = True
    assert getattr(GenerationPipelineSettings.model_validate(payload), key) is True


def test_planner_artifact_identity_follows_the_configured_descriptor() -> None:
    import json

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    vlm = resolved.settings.vlm
    assert vlm is not None
    descriptor = vlm.descriptor("planner")
    fields = {
        "artifact_repository": descriptor.artifact_repository,
        "artifact_revision": descriptor.artifact_revision,
        "artifact_hashes": descriptor.artifact_hashes,
        "runtime": descriptor.runtime,
        "runtime_revision": descriptor.runtime_revision,
    }

    def digest(value: dict[str, Any]) -> str:
        text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()

    assert qwen_artifact_identity(resolved) == digest(fields)
    assert digest({**fields, "artifact_revision": "f" * 40}) != digest(fields)


# ----------------------------------------------------------------------------- mint and recording


def test_qwen_mint_requires_identity_digest_artifact_and_revision() -> None:
    provider = qwen_provider(QwenDouble([REFUSED_PAYLOAD]))
    binding = provider._local_reply(owned(REFUSED_PAYLOAD))
    assert binding == PlannerLocalReplyBinding(
        provider_id=EXTERNAL.provider_id,
        model_id=EXTERNAL.model_id,
        runtime_revision=REVISION,
        artifact_identity_sha256=ARTIFACT,
        reply_sha256=hashlib.sha256(REFUSED_PAYLOAD.encode()).hexdigest(),
    )
    assert provider._local_reply(owned(REFUSED_PAYLOAD, model_identity=None)) is None
    assert provider._local_reply(owned(REFUSED_PAYLOAD, model_identity="other")) is None
    stale = owned(REFUSED_PAYLOAD)
    object.__setattr__(stale, "sha256", "e" * 64)
    assert provider._local_reply(stale) is None
    assert qwen_provider(QwenDouble(["{}"]), artifact=None)._local_reply(owned("{}")) is None
    unrevised = EXTERNAL.model_copy(update={"runtime_revision": None})
    assert qwen_provider(QwenDouble(["{}"]), descriptor=unrevised)._local_reply(owned("{}")) is None
    with pytest.raises(ValueError, match="artifact digest"):
        qwen_provider(QwenDouble(["{}"]), artifact="AB" * 32)


def _binding(**updates: Any) -> PlannerLocalReplyBinding:
    values = {
        "provider_id": EXTERNAL.provider_id,
        "model_id": EXTERNAL.model_id,
        "runtime_revision": REVISION,
        "artifact_identity_sha256": ARTIFACT,
        "reply_sha256": hashlib.sha256(REFUSED_PAYLOAD.encode()).hexdigest(),
    }
    return PlannerLocalReplyBinding(**{**values, **updates})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "damaged",
    [None, "provider", "model", "revision", "artifact", "reply", "no-config", "kind", "json"],
)
async def test_the_planner_records_only_a_matching_binding(damaged: str | None) -> None:
    content = NOT_JSON if damaged == "json" else REFUSED_PAYLOAD
    updates = {
        "provider": {"provider_id": "other-provider"},
        "model": {"model_id": "other-model"},
        "revision": {"runtime_revision": "1" * 40},
        "artifact": {"artifact_identity_sha256": OTHER_ARTIFACT},
        "reply": {"reply_sha256": "e" * 64},
    }.get(damaged or "", {})
    completion = PlannerProviderCompletion(
        provider_id=EXTERNAL.provider_id,
        model_id=EXTERNAL.model_id,
        content=content,
        sha256=hashlib.sha256(content.encode()).hexdigest(),
        local_reply=_binding(**updates),
    )
    # ``kind``: a labelled descriptor of another provider kind (unvalidated copy).
    descriptor = (
        EXTERNAL
        if damaged != "kind"
        else EXTERNAL.model_copy(update={"provider_kind": PlannerProviderKind.GEMINI})
    )
    provider = ScriptedLocal(
        descriptor, [completion], artifact=None if damaged == "no-config" else ARTIFACT
    )
    planner = RequirementPlannerService(
        primary=provider,
        max_concurrency=1,
        max_queue_size=1,
        timeout_seconds=30,
        cleanup_timeout_seconds=1,
        max_response_bytes=4096,
        include_source_image=False,
        max_attempts=1,
        local_attempts=1,
        primary_repair_attempts=0,
        order_check_timeout_seconds=None,
        language_fields_mode="off",
    )
    ledger = await plan_generation_prompt(
        planner,
        request_id="binding-test",
        original_prompt=PROMPT,
        allow_cloud=False,
        escalation_job_id="binding-test",
    )
    (attempt,) = ledger.planner_attempts
    assert attempt.outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
    assert attempt.local_reply_bound is (damaged is None)
    assert attempt.artifact_identity_sha256 == (ARTIFACT if damaged is None else None)
    # Exclude-if-default: an unbound attempt serializes exactly as before decision 1050.
    dumped = attempt.model_dump(mode="json")
    assert ("local_reply_bound" in dumped) is (damaged is None)
    assert ("artifact_identity_sha256" in dumped) is (damaged is None)


def test_attempt_evidence_refuses_an_inconsistent_binding() -> None:
    base = {
        "provider_id": LOCAL_PLANNER_PROVIDER_ID,
        "model_id": "qwen35-2b",
        "runtime_revision": REVISION,
        "attempt": PlannerAttemptKind.NORMAL,
        "outcome": PlannerAttemptOutcome.SCHEMA_FAILURE,
        "response_sha256": "a" * 64,
        "schema_error_category": "payload_validation",
        "schema_error_locations": ("requirements",),
        "schema_error_codes": ("field_invalid",),
        "local_reply_bound": True,
        "artifact_identity_sha256": ARTIFACT,
    }
    PlannerAttemptEvidence(**base)
    for change in (
        {"artifact_identity_sha256": None},
        {"local_reply_bound": False},
        {"provider_id": "claude"},
        {"outcome": PlannerAttemptOutcome.RESPONSE_FAILURE},
        {
            "schema_error_category": "json_structure",
            "schema_error_locations": (),
            "schema_error_codes": (),
        },
        {"runtime_revision": None},
    ):
        with pytest.raises(ValidationError):
            PlannerAttemptEvidence(**{**base, **change})


# ----------------------------------------------------------------------------- property


ORIGINAL = original_prompt_envelope("plain-contract", PROMPT)
H = "a" * 64
DESCRIPTORS = {"external": EXTERNAL, "managed": MANAGED, "claude": HAIKU}
FOLLOW = {
    "a1": {PlannerAttemptKind.REPAIR, PlannerAttemptKind.FRESH},
    "a3": {PlannerAttemptKind.REEVALUATION, PlannerAttemptKind.FRESH},
}
REFUSAL = (get_args(ClaudeRefusalStage)[0], get_args(ClaudeRefusalCode)[0])


FAILED = PlannerAttemptOutcome
CODES = PlannerQwenFailureCode
PAYLOAD = {
    "schema_error_category": "payload_validation",
    "schema_error_locations": ("requirements",),
    "schema_error_codes": ("field_invalid",),
}
# Valid starting points on both sides of every allowlist boundary.
ARCHETYPES: dict[str, dict[str, Any]] = {
    "bound_refusal": {
        "outcome": FAILED.SCHEMA_FAILURE,
        "response_sha256": H,
        **PAYLOAD,
        "local_reply_bound": True,
        "artifact_identity_sha256": ARTIFACT,
    },
    "unbound_refusal": {"outcome": FAILED.SCHEMA_FAILURE, "response_sha256": H, **PAYLOAD},
    "json_structure": {
        "outcome": FAILED.SCHEMA_FAILURE,
        "response_sha256": H,
        "schema_error_category": "json_structure",
    },
    "no_connection": {
        "outcome": FAILED.RESPONSE_FAILURE,
        "qwen_failure_code": CODES.SERVICE_UNAVAILABLE,
    },
    "truncated_reply": {
        "outcome": FAILED.RESPONSE_FAILURE,
        "response_sha256": H,
        "qwen_failure_code": CODES.TRUNCATED_RESPONSE,
    },
    "deadline": {"outcome": FAILED.DEADLINE_EXCEEDED},
    "provider": {"outcome": FAILED.PROVIDER_FAILURE},
    "provider_other": {
        "outcome": FAILED.PROVIDER_FAILURE,
        "qwen_failure_code": CODES.OTHER_QWEN_FAILURE,
    },
    "rate_limited": {"outcome": FAILED.RATE_LIMITED},
    "safety": {"outcome": FAILED.SAFETY_BLOCKED},
}
MUTATIONS: dict[str, dict[str, Any]] = {
    "provider": {"provider_id": "other-provider"},
    "model": {"model_id": "other-model"},
    "revision": {"runtime_revision": "1" * 40},
    "artifact": {"artifact_identity_sha256": OTHER_ARTIFACT},
    "unbind": {"local_reply_bound": False, "artifact_identity_sha256": None},
    "digest": {"response_sha256": H},
    "no_digest": {"response_sha256": None},
    "codes": {"schema_error_locations": (), "schema_error_codes": ()},
    "detail": {"provider_failure_detail": "APIStatusError:529"},
    "refusal": {"provider_refusal_stage": REFUSAL[0], "provider_refusal_code": REFUSAL[1]},
    "trigger": {"escalation_trigger": "per_request", "attempt": PlannerAttemptKind.REPAIR},
    "no_detail": {"no_detail_reason": "provider_reported"},
    **{f"qwen_{code.value}": {"qwen_failure_code": code} for code in CODES},
    "qwen_none": {"qwen_failure_code": None},
}


@st.composite
def attempt_evidence(
    draw: st.DrawFn, descriptor: PlannerProviderDescriptor, kind: PlannerAttemptKind
) -> Any:
    values: dict[str, Any] = {
        "provider_id": descriptor.provider_id,
        "model_id": descriptor.model_id,
        "runtime_revision": descriptor.runtime_revision,
        "attempt": kind,
        **ARCHETYPES[draw(st.sampled_from(sorted(ARCHETYPES)))],
    }
    try:
        PlannerAttemptEvidence(**values)
    except ValidationError:
        # A local binding of a non-local descriptor is not constructible: drop it.
        values.update(MUTATIONS["unbind"])
    for name in draw(st.lists(st.sampled_from(sorted(MUTATIONS)), max_size=2)):
        candidate = {**values, **MUTATIONS[name]}
        try:
            PlannerAttemptEvidence(**candidate)
        except ValidationError:
            continue
        values = candidate
    return PlannerAttemptEvidence(**values)


def spec_clean(item: PlannerAttemptEvidence, descriptor: PlannerProviderDescriptor) -> bool:
    return (
        item.provider_id == descriptor.provider_id
        and item.model_id == descriptor.model_id
        and item.runtime_revision == descriptor.runtime_revision
        and item.escalation_trigger is None
        and item.provider_refusal_stage is None
        and item.provider_failure_detail is None
        and item.no_detail_reason is None
        and not item.response_identity_verified
    )


def spec_kinds(attempts: tuple[PlannerAttemptEvidence, ...], follow: set[Any]) -> bool:
    return (
        1 <= len(attempts) <= MAX_EVIDENCE_ATTEMPTS
        and attempts[0].attempt is PlannerAttemptKind.NORMAL
        and all(item.attempt in follow for item in attempts[1:])
    )


def spec_a1(attempts: Any, name: str, current: bool) -> bool:
    descriptor = DESCRIPTORS[name]
    return (
        current
        and name == "external"
        and spec_kinds(attempts, FOLLOW["a1"])
        and all(
            spec_clean(item, descriptor)
            and item.outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
            and item.schema_error_category == "payload_validation"
            and item.schema_error_codes
            and item.response_sha256 is not None
            and item.qwen_failure_code is None
            and item.local_reply_bound
            and item.artifact_identity_sha256 == ARTIFACT
            for item in attempts
        )
    )


def spec_a3(attempts: Any, name: str, current: bool) -> bool:
    descriptor = DESCRIPTORS[name]

    def reply_less(item: PlannerAttemptEvidence) -> bool:
        code = item.qwen_failure_code
        return (
            item.response_sha256 is None
            and item.schema_error_category is None
            and not item.local_reply_bound
            and (
                (item.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED and code is None)
                # Review F2: OTHER_QWEN_FAILURE may follow a reply; refused.
                or (item.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE and code is None)
                or (
                    item.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
                    and code is PlannerQwenFailureCode.SERVICE_UNAVAILABLE
                )
            )
        )

    return (
        current
        and name in {"external", "managed"}
        and spec_kinds(attempts, FOLLOW["a3"])
        and all(spec_clean(item, descriptor) and reply_less(item) for item in attempts)
    )


@settings(max_examples=400, deadline=None)
@given(
    data=st.data(),
    name=st.sampled_from(sorted(DESCRIPTORS)),
    count=st.integers(min_value=1, max_value=3),
    current=st.booleans(),
)
def test_admission_holds_iff_the_allowlist_holds(
    data: st.DataObject, name: str, count: int, current: bool
) -> None:
    descriptor = DESCRIPTORS[name]
    # Distinct kinds (a ledger keeps one attempt per provider and kind), usually NORMAL first.
    kinds = list(data.draw(st.permutations(list(PlannerAttemptKind))))
    if data.draw(st.booleans()) or data.draw(st.booleans()):
        kinds.remove(PlannerAttemptKind.NORMAL)
        kinds.insert(0, PlannerAttemptKind.NORMAL)
    attempts = tuple(data.draw(attempt_evidence(descriptor, kind)) for kind in kinds[:count])
    try:
        ledger = RequirementLedger(
            contract_version="3",
            ledger_id="plain-dispatch-1050",
            original_prompt_id=ORIGINAL.prompt_id,
            original_prompt_sha256=ORIGINAL.sha256,
            status=LedgerStatus.NEEDS_REVIEW,
            coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
            requirements=(),
            diagnostics=(LedgerDiagnostic(code="planner-failed", message="Synthetic failure"),),
            planner_attempts=attempts,
        )
    except ValidationError:
        assume(False)
        raise
    original = ORIGINAL if current else original_prompt_envelope("stale-contract", PROMPT)
    a1 = local_payload_rejection(
        ledger, original=original, descriptor=descriptor, artifact_identity_sha256=ARTIFACT
    )
    a3 = local_planner_unavailable(ledger, original=original, descriptor=descriptor)
    assert a1 is spec_a1(attempts, name, current)
    assert a3 is spec_a3(attempts, name, current)
    assert not (a1 and a3)
    # A received reply that is not a payload refusal never admits anything.
    if any(
        item.response_sha256 is not None
        and item.outcome is not PlannerAttemptOutcome.SCHEMA_FAILURE
        for item in attempts
    ):
        assert not a1 and not a3
    # 1040 stays a Claude-only route: a local descriptor never satisfies it.
    if name != "claude":
        assert not authenticated_payload_rejection(
            ledger, original=original, descriptor=descriptor, allow_cloud=True
        )
    # A different configured artifact digest always refuses A1.
    assert not local_payload_rejection(
        ledger, original=original, descriptor=descriptor, artifact_identity_sha256=OTHER_ARTIFACT
    ) or all(item.artifact_identity_sha256 == OTHER_ARTIFACT for item in attempts)
    assert not local_payload_rejection(
        ledger, original=original, descriptor=descriptor, artifact_identity_sha256=None
    )


@pytest.mark.parametrize("code", list(CODES), ids=lambda code: code.value)
@pytest.mark.parametrize("descriptor", [MANAGED, EXTERNAL], ids=["managed", "external"])
def test_a3_admits_a_reply_less_response_failure_only_for_no_connection(
    code: PlannerQwenFailureCode, descriptor: PlannerProviderDescriptor
) -> None:
    # Deterministic boundary of the property above: a reply-less response failure is admitted
    # only for the client's ``service_unavailable`` (no connection); busy, invalid request,
    # truncation and every other code stay stopped.
    ledger = RequirementLedger(
        contract_version="3",
        ledger_id="plain-dispatch-1050",
        original_prompt_id=ORIGINAL.prompt_id,
        original_prompt_sha256=ORIGINAL.sha256,
        status=LedgerStatus.NEEDS_REVIEW,
        coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
        requirements=(),
        diagnostics=(LedgerDiagnostic(code="planner-failed", message="Synthetic failure"),),
        planner_attempts=(
            PlannerAttemptEvidence(
                provider_id=descriptor.provider_id,
                model_id=descriptor.model_id,
                runtime_revision=descriptor.runtime_revision,
                attempt=PlannerAttemptKind.NORMAL,
                outcome=PlannerAttemptOutcome.RESPONSE_FAILURE,
                qwen_failure_code=code,
            ),
        ),
    )
    admitted = local_planner_unavailable(ledger, original=ORIGINAL, descriptor=descriptor)
    assert admitted is (code is PlannerQwenFailureCode.SERVICE_UNAVAILABLE)
    assert not local_payload_rejection(
        ledger, original=ORIGINAL, descriptor=descriptor, artifact_identity_sha256=ARTIFACT
    )


def plain_ledger(*attempts: PlannerAttemptEvidence) -> RequirementLedger:
    return RequirementLedger(
        contract_version="3",
        ledger_id="plain-dispatch-1050",
        original_prompt_id=ORIGINAL.prompt_id,
        original_prompt_sha256=ORIGINAL.sha256,
        status=LedgerStatus.NEEDS_REVIEW,
        coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
        requirements=(),
        diagnostics=(LedgerDiagnostic(code="planner-failed", message="Synthetic failure"),),
        planner_attempts=attempts,
    )


def attempt_of(descriptor: PlannerProviderDescriptor, **values: Any) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        provider_id=descriptor.provider_id,
        model_id=descriptor.model_id,
        runtime_revision=descriptor.runtime_revision,
        attempt=PlannerAttemptKind.NORMAL,
        **values,
    )


@pytest.mark.parametrize("code", [None, PlannerQwenFailureCode.OTHER_QWEN_FAILURE])
def test_a3_admits_a_provider_failure_only_without_a_qwen_code(
    code: PlannerQwenFailureCode | None,
) -> None:
    # Review F2: OTHER_QWEN_FAILURE collapses evidence_write_failed (after a reply), the
    # provider's lease-close failure after a reply and request-side refusals; only the
    # code-less service (launcher) failure is reply-less.
    ledger = plain_ledger(
        attempt_of(MANAGED, outcome=PlannerAttemptOutcome.PROVIDER_FAILURE, qwen_failure_code=code)
    )
    assert local_planner_unavailable(ledger, original=ORIGINAL, descriptor=MANAGED) is (
        code is None
    )


# Each refusing conjunct of ``_single_route_chain``, set on an otherwise admitted attempt. The
# classifier reads only whether the field is set, so an unvalidated copy with any non-default
# value isolates that one conjunct (fields whose valid values need a whole fold or repair
# context get a labelled sentinel).
SENTINEL = object()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("escalation_trigger", "per_request"),
        ("escalation_failure_code", "budget_exhausted"),
        ("provider_refusal_stage", REFUSAL[0]),
        ("provider_refusal_code", REFUSAL[1]),
        ("provider_failure_detail", "APIStatusError:529"),
        ("repair_skip_reason", "planner_repair_skipped_undeclared_negative"),
        ("no_detail_reason", "provider_reported"),
        ("detail", SENTINEL),
        ("order_check", SENTINEL),
        ("operation_retag", SENTINEL),
        ("response_identity_verified", True),
    ],
)
def test_every_refusing_chain_conjunct_refuses_a1_and_a3(field: str, value: Any) -> None:
    a1_attempt = attempt_of(EXTERNAL, **ARCHETYPES["bound_refusal"])
    a3_attempt = attempt_of(MANAGED, **ARCHETYPES["no_connection"])
    assert local_payload_rejection(
        plain_ledger(a1_attempt),
        original=ORIGINAL,
        descriptor=EXTERNAL,
        artifact_identity_sha256=ARTIFACT,
    )
    assert local_planner_unavailable(
        plain_ledger(a3_attempt), original=ORIGINAL, descriptor=MANAGED
    )
    a1_bad = plain_ledger(a1_attempt).model_copy(
        update={"planner_attempts": (a1_attempt.model_copy(update={field: value}),)}
    )
    a3_bad = plain_ledger(a3_attempt).model_copy(
        update={"planner_attempts": (a3_attempt.model_copy(update={field: value}),)}
    )
    assert not local_payload_rejection(
        a1_bad, original=ORIGINAL, descriptor=EXTERNAL, artifact_identity_sha256=ARTIFACT
    )
    assert not local_planner_unavailable(a3_bad, original=ORIGINAL, descriptor=MANAGED)


@pytest.mark.asyncio
@pytest.mark.parametrize("body", ["evidence-write-failed", "truncated-with-digest"])
@pytest.mark.parametrize("close", ["deadline", "service-error"])
async def test_a3_reply_bearing_failure_replaced_by_a_failing_close_stays_stopped(
    tmp_path: Path, body: str, close: str
) -> None:
    # Review G1: a body failure raised after a reply arrived, whose error the managed lease's
    # ``finally`` then replaces with its close deadline or stop failure (qwen_client.py
    # 2047-2076), is recorded as OTHER_QWEN_FAILURE and never dispatched as reply-less.
    body_error = (
        QwenClientError("evidence_write_failed", "labelled post-reply")
        if body == "evidence-write-failed"
        else QwenClientError("truncated_response", "labelled", raw_responses=(owned("{"),))
    )
    close_error: BaseException = (
        QwenClientError("deadline_exceeded", "labelled close")
        if close == "deadline"
        else QwenServiceError("labelled stop failure")
    )
    generator = RecordingGenerator()
    provider = qwen_provider(
        QwenDouble([body_error]),
        descriptor=MANAGED,
        close_error=close_error,
        close_after_failure=True,
    )
    service = local_pipeline(tmp_path, generator, provider, settings=keys(a3=True))
    try:
        job = await run_job(service)
        assert job.state is State.FAILED and job.reason_code == "planner_identity_missing"
        assert not generator.calls and "original_prompt_dispatch" not in job.record
        evidence = job.record["failure_evidence"]["attempts"]
        assert [(item["outcome"], item.get("qwen_failure_code")) for item in evidence] == [
            ("provider_failure", "other_qwen_failure")
        ]
    finally:
        await service.aclose()
