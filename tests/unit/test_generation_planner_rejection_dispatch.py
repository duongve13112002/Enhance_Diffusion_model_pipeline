"""Decision 1040 through real planner/orchestration code and labelled transport doubles."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.candidate_text import CandidateTextChecker
from image_correction.claude_requirement_provider import claude_planner_descriptor
from image_correction.config import GenerationPipelineSettings, TextVerificationSettings
from image_correction.generation_jobs import GenerationJobState as State
from image_correction.generation_pipeline import (
    PLANNER_PAYLOAD_REJECTED,
    GenerationPipelineError,
    GenerationPipelineService,
    GenerationSubmission,
    RequestImage,
    recorded_prompt_texts,
)
from image_correction.generation_pipeline_runtime import (
    GeneratorClients,
    ProductionGenerationStages,
)
from image_correction.generation_planning import authenticated_payload_rejection
from image_correction.generation_registry import GeminiGeneratorSettings
from image_correction.generation_retrieval import original_prompt_envelope
from image_correction.image_generation import GenerationError
from image_correction.likeness_block import LIKENESS_UNVERIFIED_CODE
from image_correction.planner_schema_diagnostics import PlannerSchemaClassification
from image_correction.prompt_budget import PROMPT_TOO_LONG_CODE
from image_correction.reference_dispatch import observe_generation_dispatch
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LedgerDiagnostic,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerRejectedResponseIdentity,
    RequirementPlannerService,
)
from tests.config_factories import (
    gemini_generator_payload,
    text_reader_payload,
    text_verification_payload,
)
from tests.unit.generation_acceptance_doubles import ScriptedTransport, png_bytes, real_verifier
from tests.unit.generation_budget_doubles import word_budget_factory
from tests.unit.generation_pipeline_doubles import GENERATOR, build_store, pipeline_settings
from tests.unit.test_generation_retrieval import PLANNER
from tests.unit.test_planner_response_identity import (
    _envelope,
    _named_window_settings,
    _planner,
    _SdkHTTPDouble,
)
from tests.unit.test_requirement_planner import ScriptedProvider

ACTOR = "actor-plain-test"
PROMPT = "  A lantern next to two bowls. Ánh sáng dịu.  "
RESPONSE_HASH = hashlib.sha256(b"{}").hexdigest()
HAIKU = claude_planner_descriptor("claude-haiku-5-5")
LOCAL = PlannerProviderDescriptor(
    provider_id="local",
    provider_kind=PlannerProviderKind.LOCAL,
    model_id="qwen35-2b",
    runtime_revision="managed-local-r1",
    deployment_mode=PlannerDeploymentMode.MANAGED_LOCAL,
    production_eligible=True,
    structured_repair=False,
    cloud_first=False,
    local_runtime=True,
)


def schema_rejection(**updates: Any) -> PlannerProviderError:
    receipt = PlannerRejectedResponseIdentity(HAIKU.provider_id, HAIKU.model_id, RESPONSE_HASH)
    details = {
        "response_sha256": RESPONSE_HASH,
        "response_identity": receipt,
        "schema_classification": PlannerSchemaClassification(
            "payload_validation", ("requirements",), ("field_invalid",)
        ),
    }
    return PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE, **{**details, **updates})


class RecordingGenerator:
    def __init__(self, *, busy: bool = False, block: bool = False) -> None:
        self.identity: dict[str, Any] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.busy = busy
        self.block = block
        self.started = asyncio.Event()

    async def generate(self, prompt: str, **fields: Any) -> dict[str, Any]:
        self.calls.append((prompt, fields))
        observe_generation_dispatch(())
        self.started.set()
        if self.busy:
            raise GenerationError("overloaded", 429)
        if self.block:
            await asyncio.Future[None]()
        images = tuple(png_bytes("red", (8, 6 + index)) for index in range(fields["n"]))
        return {
            "request": {"seed": fields["seed"]},
            "identity": self.identity,
            "images": images,
            "image_sha256s": tuple(hashlib.sha256(image).hexdigest() for image in images),
        }

    async def close(self) -> None:
        pass


class CorrectionMustNotRun:
    """Only lifecycle management is available on this correction double."""

    async def aclose(self) -> None:
        pass


def job_pipeline(
    tmp_path: Path,
    generator: RecordingGenerator,
    *,
    settings: GenerationPipelineSettings | None = None,
    descriptor: PlannerProviderDescriptor = HAIKU,
    outcomes: list[str | PlannerProviderError] | None = None,
    cloud_authorized: bool = True,
    resume: bool = False,
    **service_kwargs: Any,
) -> GenerationPipelineService:
    settings = settings or pipeline_settings()
    provider = ScriptedProvider(descriptor.provider_kind, outcomes or [schema_rejection()])
    provider.descriptor = descriptor
    planner = RequirementPlannerService(
        primary=provider,
        max_concurrency=1,
        max_queue_size=1,
        timeout_seconds=30,
        cleanup_timeout_seconds=1,
        max_response_bytes=4096,
        include_source_image=False,
        max_attempts=2,
        local_attempts=1,
        primary_repair_attempts=1 if outcomes is not None and len(outcomes) > 1 else 0,
        order_check_timeout_seconds=None,
        language_fields_mode="off",
    )

    def would_contact_knowledge() -> Any:
        pytest.fail("generation queried knowledge without an admissible planner payload")

    stages = ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER.model_copy(update={"planner_provider_id": descriptor.provider_id}),
        planner=planner,
        enhancer=None,
        clients=lambda _: GeneratorClients(generator, None),  # type: ignore[arg-type]
        retrieval_client_factory=would_contact_knowledge,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        cloud_authorized=cloud_authorized,
    )
    generator.identity = dict(stages.limits(GENERATOR).identity)
    return GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path, interruption_policy="resume" if resume else "fail"),
        stages=stages,
        config_sha256="c" * 64,
        **service_kwargs,
    )


async def submit(
    service: GenerationPipelineService, *, images: tuple[bytes, ...] = (), **values: Any
) -> str:
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key="plain-test-key",
        submission=GenerationSubmission(PROMPT, **{"n": 1, "allow_cloud": True, **values}),
        images=images,
    )
    assert created
    return job.job_id


def allow_batch(settings: GenerationPipelineSettings, max_n: int) -> GenerationPipelineSettings:
    local = settings.generators[GENERATOR]
    assert local.kind == "openai_images" and local.client is not None
    request = local.client.request.model_copy(update={"max_n": max_n})
    client = local.client.model_copy(update={"request": request})
    candidate = local.model_copy(update={"client": client})
    return settings.model_copy(update={"generators": {**settings.generators, GENERATOR: candidate}})


def allow_references(settings: GenerationPipelineSettings) -> GenerationPipelineSettings:
    local = settings.generators[GENERATOR]
    assert local.kind == "openai_images" and local.client is not None
    reference = local.client.reference_generation.model_copy(update={"enabled": True})
    client = local.client.model_copy(update={"reference_generation": reference})
    candidate = local.model_copy(update={"client": client})
    return settings.model_copy(update={"generators": {**settings.generators, GENERATOR: candidate}})


def text_checker(default_mode: str) -> CandidateTextChecker:
    payload = text_verification_payload(
        default_mode=default_mode,
        min_agreeing_readers=1,
        readers=[text_reader_payload("vlm", endpoints=[{"url": "http://127.0.0.1:8095"}])],
    )
    return CandidateTextChecker(TextVerificationSettings.model_validate(payload), lambda: ())


@pytest.mark.asyncio
async def test_authenticated_rejection_dispatches_original_in_one_full_batch(
    tmp_path: Path,
) -> None:
    generator = RecordingGenerator()
    settings = allow_batch(pipeline_settings(), 2)
    retrieval = settings.retrieval.model_copy(update={"mode": "auto", "catalogue_required": True})
    settings = settings.model_copy(update={"retrieval": retrieval})
    service = job_pipeline(tmp_path, generator, settings=settings)
    try:
        job_id = await submit(service, n=2, seed=9)
        await service.wait_idle()
        job, prompt = await service.prompt_text_view(ACTOR, job_id)
        assert job.state is State.COMPLETED_UNVERIFIED
        assert job.reason_code == PLANNER_PAYLOAD_REJECTED
        assert job.record["result"]["passed"] is False
        assert job.record["deliverable"]["label"] == "unverified"
        assert "planner_attribution" not in job.record
        assert job.record["failure_evidence"]["requirement_count"] == 0
        attempt = job.record["failure_evidence"]["attempts"][0]
        assert attempt["response_identity_verified"] is True
        assert attempt["schema_error_category"] == "payload_validation"
        assert attempt["runtime_revision"] == HAIKU.runtime_revision
        assert attempt["model_id"] == HAIKU.model_id
        assert job.record["retrieval"] == {"status": "skipped", "reason": PLANNER_PAYLOAD_REJECTED}
        assert generator.calls == [(PROMPT, {"n": 2, "seed": 9, "size": "1024x1024"})]
        assert job.record["original_prompt_sha256"] == hashlib.sha256(PROMPT.encode()).hexdigest()
        assert prompt is not None and prompt.generator_prompt == PROMPT and not prompt.requirements
        assert (await service.candidate_bytes(ACTOR, job_id, 1))[1] == "image/png"
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "gate",
    [
        "missing-identity",
        "wrong-model",
        "stale-digest",
        "malformed-json",
        "model-safety",
        "refused-repair",
        "disabled",
        "no-request-grant",
        "no-profile-grant",
        "managed-local",
    ],
)
async def test_unproven_or_disabled_route_sends_nothing(tmp_path: Path, gate: str) -> None:
    generator = RecordingGenerator()
    outcomes: list[str | PlannerProviderError] = [schema_rejection()]
    descriptor = HAIKU
    if gate == "missing-identity":
        outcomes = [schema_rejection(response_identity=None)]
    elif gate == "wrong-model":
        outcomes = [
            schema_rejection(
                response_identity=PlannerRejectedResponseIdentity(
                    HAIKU.provider_id, "other-model", RESPONSE_HASH
                )
            )
        ]
    elif gate == "stale-digest":
        outcomes = [
            schema_rejection(
                response_identity=PlannerRejectedResponseIdentity(
                    HAIKU.provider_id, HAIKU.model_id, "a" * 64
                )
            )
        ]
    elif gate == "malformed-json":
        outcomes = [
            schema_rejection(
                schema_classification=PlannerSchemaClassification("json_structure", (), ())
            )
        ]
    elif gate == "model-safety":
        outcomes = [PlannerProviderError(PlannerAttemptOutcome.SAFETY_BLOCKED)]
    elif gate == "refused-repair":
        outcomes = [
            schema_rejection(refused_content="{}"),
            PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False),
        ]
    elif gate == "managed-local":
        descriptor = LOCAL
        outcomes = ["{}"]

    service = job_pipeline(
        tmp_path,
        generator,
        descriptor=descriptor,
        outcomes=outcomes,
        settings=pipeline_settings(
            dispatch_original_on_planner_schema_rejection=gate != "disabled"
        ),
        cloud_authorized=gate != "no-profile-grant",
    )
    try:
        job_id = await submit(service, allow_cloud=gate != "no-request-grant")
        await service.wait_idle()
        job = await service.get(ACTOR, job_id)
        # Decision 1083: a provider's safety refusal stops under its own name.
        refused = gate == "model-safety"
        expected = "planner_safety_blocked" if refused else "planner_identity_missing"
        assert job.state is State.FAILED and job.reason_code == expected
        assert not generator.calls and job.record.get("deliverable") is None
        if gate == "refused-repair":
            attempts = job.record["failure_evidence"]["attempts"]
            assert [attempt["outcome"] for attempt in attempts] == [
                "response_failure",
                "deadline_exceeded",
            ]
    finally:
        await service.aclose()


@pytest.mark.asyncio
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
async def test_existing_request_and_profile_gates_refuse_dispatch(
    tmp_path: Path, gate: str
) -> None:
    generator = RecordingGenerator()
    settings = allow_batch(pipeline_settings(), 1)
    request: dict[str, Any] = {}
    checker = None
    if gate in {"explicit-text", "profile-text", "expected-text"}:
        default_mode = "strict" if gate == "profile-text" else "lenient"
        checker = text_checker(default_mode)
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
    service = job_pipeline(
        tmp_path,
        generator,
        settings=settings,
        text_checker=checker,
        corrector=CorrectionMustNotRun() if gate == "input-image" else None,
    )
    try:
        job_id = await submit(service, **request)
        await service.wait_idle()
        job = await service.get(ACTOR, job_id)
        assert job.state is State.FAILED
        assert job.reason_code == reason
        assert not generator.calls and job.record.get("deliverable") is None
        assert job.record["failure_evidence"]["attempts"][0]["response_identity_verified"] is True
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_rejected_payload_does_not_inherit_the_generators_busy_retry_budget(
    tmp_path: Path,
) -> None:
    generator = RecordingGenerator(busy=True)
    settings = pipeline_settings()
    admission = settings.admission.model_copy(update={"generator_busy_retries": 3})
    service = job_pipeline(
        tmp_path, generator, settings=settings.model_copy(update={"admission": admission})
    )
    try:
        job_id = await submit(service)
        await service.wait_idle()
        job = await service.get(ACTOR, job_id)
        assert job.state is State.FAILED and job.reason_code == "generator_busy"
        assert len(generator.calls) == 1
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_restart_never_redispatches_the_saved_original_prompt(tmp_path: Path) -> None:
    generator = RecordingGenerator(block=True)
    service = job_pipeline(tmp_path, generator, resume=True)
    try:
        job_id = await submit(service)
        await asyncio.wait_for(generator.started.wait(), timeout=30)
    finally:
        await service.aclose()

    new_generator = RecordingGenerator()
    resumed = job_pipeline(tmp_path, new_generator, resume=True)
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
@pytest.mark.parametrize(
    "scenario", ["success", "busy", "preflight", "interrupted", "busy-recorded"]
)
async def test_transport_attempt_and_prompt_evidence_via_sdks(
    tmp_path: Path, scenario: str
) -> None:
    """Real Claude and Images SDKs with inert HTTP transports and dummy credentials."""

    pytest.importorskip("anthropic")
    pytest.importorskip("httpx2")
    openai = pytest.importorskip("openai")

    import base64
    import json

    import httpx

    from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
    from image_correction.image_generation import GenerationResult, normalize_generation
    from image_correction.image_generation_client import AsyncImageGenerationClient
    from tests.unit.claude_fixtures import client as claude_stage_client

    claude_http = _SdkHTTPDouble(_envelope())
    stage, ledger, _ = claude_stage_client(tmp_path, configured=_named_window_settings())
    stage._client_factory = claude_http
    planner = _planner(ClaudeRequirementPlannerProvider(stage))
    settings = pipeline_settings()
    generator = settings.generators[GENERATOR]
    assert generator.kind == "openai_images" and generator.client is not None
    endpoint = generator.client
    if scenario == "preflight":
        denied = endpoint.request.model_copy(update={"max_prompt_tokens": 1})
        endpoint = endpoint.model_copy(update={"request": denied})
        generator = generator.model_copy(update={"client": endpoint})
        settings = settings.model_copy(
            update={"generators": {**settings.generators, GENERATOR: generator}}
        )
    if scenario in {"preflight", "busy-recorded"}:
        recording = settings.prompt_text_record.model_copy(update={"enabled": True})
        settings = settings.model_copy(update={"prompt_text_record": recording})
    seen: list[dict[str, Any]] = []
    sent = asyncio.Event()

    async def image_http(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append(payload)
        sent.set()
        if scenario == "interrupted":
            await asyncio.Future[None]()
        if scenario.startswith("busy"):
            return httpx.Response(429, json={"error": {"code": "overloaded"}})
        submitted = normalize_generation(payload, endpoint.request, request_id="plain-image-test")
        data = png_bytes("blue", submitted.dimensions)
        result = GenerationResult(
            request_id=submitted.request_id,
            request_sha256=submitted.digest,
            identity=endpoint.identity,
            images=(base64.b64encode(data).decode(),),
            image_sha256s=(hashlib.sha256(data).hexdigest(),),
            output_format=submitted.output_format,
            size=submitted.size,
            effective_seeds=(submitted.seed,),
        )
        return httpx.Response(
            200,
            json=result.response(
                submitted, identity=endpoint.identity, max_bytes=endpoint.max_candidate_bytes
            ),
        )

    local = AsyncImageGenerationClient(
        endpoint, tmp_path, lambda: "fixture-key", transport=object()
    )
    local._transport = None
    local._client = openai.AsyncOpenAI(
        api_key="fixture-key",
        base_url=endpoint.base_url,
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(image_http), trust_env=False),
    )

    def no_knowledge() -> Any:
        pytest.fail("generation queried knowledge without an admissible planner payload")

    runtime = ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER.model_copy(update={"planner_provider_id": HAIKU.provider_id}),
        planner=planner,
        enhancer=None,
        clients=lambda _: GeneratorClients(local, None),
        retrieval_client_factory=no_knowledge,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        cloud_authorized=True,
    )
    jobs = tmp_path / "jobs"
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(
            jobs, interruption_policy="resume" if scenario == "interrupted" else "fail"
        ),
        stages=runtime,
        config_sha256="c" * 64,
    )
    try:
        job_id = await submit(service, seed=9)
        if scenario == "interrupted":
            await asyncio.wait_for(sent.wait(), timeout=30)
            await service.aclose()
            new_generator = RecordingGenerator()
            recovered = job_pipeline(jobs, new_generator, settings=settings, resume=True)
            try:
                await recovered.start()
                job, prompt = await recovered.prompt_text_view(ACTOR, job_id)
                assert job.state is State.FAILED
                assert job.reason_code == "resume_original_prompt_dispatch_interrupted"
                assert job.record["original_prompt_dispatch"]["transport_attempts"] is None
                assert prompt is None and not new_generator.calls
            finally:
                await recovered.aclose()
        else:
            await service.wait_idle()
            job, prompt = await service.prompt_text_view(ACTOR, job_id)
            observed = job.record["original_prompt_dispatch"]
            assert observed["reason"] == PLANNER_PAYLOAD_REJECTED
            assert observed["transport_attempts"] == len(seen)
            texts = recorded_prompt_texts(job.record["prompt"])
            assert bool(texts) == (scenario == "busy-recorded")
            if texts:
                assert tuple(texts.values()) == (PROMPT,)
            if scenario == "preflight":
                assert job.state is State.FAILED and job.reason_code == PROMPT_TOO_LONG_CODE
                assert prompt is None and not seen
            else:
                assert prompt is not None and prompt.generator_prompt.encode() == PROMPT.encode()
                if scenario.startswith("busy"):
                    assert job.state is State.FAILED and job.reason_code == "generator_busy"
                    assert job.record["generation"]["produced"] == 0
                    assert job.record.get("deliverable") is None
                else:
                    assert job.state is State.COMPLETED_UNVERIFIED
                    assert job.record["result"]["passed"] is False
                    assert job.record["generation"]["produced"] == 1
        assert len(claude_http.requests) == ledger.counts()["successful"] == 1
        assert len(seen) == (0 if scenario == "preflight" else 1)
        if seen:
            assert seen[0]["prompt"].encode() == PROMPT.encode()
            assert (seen[0]["seed"], seen[0]["n"], seen[0]["size"]) == (9, 1, "1024x1024")
    finally:
        await service.aclose()
        await local.close()


@pytest.mark.parametrize("bad_value", [None, "true", 1, []])
def test_configuration_refuses_non_boolean_values(bad_value: object) -> None:
    payload = pipeline_settings().model_dump(mode="python")
    payload["dispatch_original_on_planner_schema_rejection"] = bad_value
    with pytest.raises(ValidationError, match="dispatch_original_on_planner_schema_rejection"):
        GenerationPipelineSettings.model_validate(payload)


def test_configuration_refuses_a_missing_policy() -> None:
    payload = pipeline_settings().model_dump(mode="python")
    del payload["dispatch_original_on_planner_schema_rejection"]
    with pytest.raises(ValidationError, match="must declare every section explicitly"):
        GenerationPipelineSettings.model_validate(payload)


@given(st.sampled_from(["request", "prompt", "provider", "model", "revision", "receipt"]))
def test_payload_rejection_needs_all_current_bindings(damaged: str) -> None:
    original = original_prompt_envelope("plain-contract", PROMPT)
    attempt = PlannerAttemptEvidence(
        provider_id=HAIKU.provider_id,
        model_id=HAIKU.model_id,
        runtime_revision=HAIKU.runtime_revision,
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.RESPONSE_FAILURE,
        response_identity_verified=True,
        response_sha256=RESPONSE_HASH,
        schema_error_category="payload_validation",
        schema_error_locations=("requirements",),
        schema_error_codes=("field_invalid",),
    )
    ledger = RequirementLedger(
        contract_version="3",
        ledger_id="plain-dispatch-test",
        original_prompt_id=original.prompt_id,
        original_prompt_sha256=original.sha256,
        status=LedgerStatus.NEEDS_REVIEW,
        coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
        requirements=(),
        diagnostics=(LedgerDiagnostic(code="schema-rejected", message="Synthetic rejection"),),
        planner_attempts=(attempt,),
    )
    assert authenticated_payload_rejection(
        ledger, original=original, descriptor=HAIKU, allow_cloud=True
    )
    if damaged == "request":
        original = original_prompt_envelope("stale-contract", PROMPT)
    elif damaged == "prompt":
        original = original_prompt_envelope("plain-contract", PROMPT + " \u0301")
    else:
        changes: dict[str, dict[str, Any]] = {
            "provider": {"provider_id": "other-provider"},
            "model": {"model_id": "other-model"},
            "revision": {"runtime_revision": "stale-release"},
            "receipt": {"response_sha256": None},
        }
        changed = attempt.model_copy(update=changes[damaged])
        ledger = ledger.model_copy(update={"planner_attempts": (changed,)})
    assert not authenticated_payload_rejection(
        ledger, original=original, descriptor=HAIKU, allow_cloud=True
    )


@pytest.mark.asyncio
async def test_invalid_request_fails_before_dispatch(tmp_path: Path) -> None:
    generator = RecordingGenerator()
    service = job_pipeline(tmp_path, generator)
    try:
        with pytest.raises(GenerationPipelineError, match="prompt_invalid"):
            await service.submit(
                actor_id=ACTOR,
                idempotency_key="bad-request",
                submission=GenerationSubmission("bad\x00"),
            )
        assert not generator.calls
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["cancel", "deadline"])
async def test_stop_after_planning_but_before_dispatch_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    generator = RecordingGenerator()
    time_before_send = [0.0]
    ready = asyncio.Event()
    advance = asyncio.Event()
    service = job_pipeline(tmp_path, generator, monotonic=lambda: time_before_send[0])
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
            time_before_send[0] += 10_000
        advance.set()
        await service.wait_idle()
        job = await service.get(ACTOR, job_id)
        assert job.state is (State.CANCELLED if stop == "cancel" else State.TIMED_OUT)
        assert not generator.calls and job.record.get("deliverable") is None
    finally:
        advance.set()
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["budget", "fanout", "retry", "authority"])
async def test_hosted_route_requires_existing_capacity_authority_and_single_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    generator = RecordingGenerator()
    settings = pipeline_settings()
    hosted = GeminiGeneratorSettings.model_validate(
        gemini_generator_payload(
            max_transport_attempts=2 if failure == "retry" else 1,
        )
    )
    settings = settings.model_copy(update={"generators": {**settings.generators, "gemini": hosted}})

    async def remaining_calls(_stages: ProductionGenerationStages, _generator_id: str) -> int:
        return 0 if failure == "budget" else 2

    async def unexpected_cloud_send(*_args: Any, **_kwargs: Any) -> None:
        pytest.fail("generation reached a hosted transport without authority for a single send")

    monkeypatch.setattr(ProductionGenerationStages, "remaining_cloud_calls", remaining_calls)
    monkeypatch.setattr(ProductionGenerationStages, "_generate_hosted", unexpected_cloud_send)
    service = job_pipeline(tmp_path, generator, settings=settings)
    try:
        n = 2 if failure == "fanout" else 1
        if failure in {"budget", "authority"}:
            reason = "cloud_budget_exhausted" if failure == "budget" else "cloud_not_allowed"
            with pytest.raises(GenerationPipelineError, match=reason):
                await submit(
                    service, n=n, generator_id="gemini", allow_cloud=failure != "authority"
                )
        else:
            job_id = await submit(service, n=n, generator_id="gemini")
            await service.wait_idle()
            job = await service.get(ACTOR, job_id)
            assert job.reason_code == "original_prompt_requires_single_dispatch"
        assert not generator.calls
    finally:
        await service.aclose()
