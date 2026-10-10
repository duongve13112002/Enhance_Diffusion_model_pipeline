"""Production stages of the generation pipeline over labelled doubles.

Every collaborator (planner call, enhancer, generator clients, DINO factory) is a recording
double; nothing here is live inference. The orchestrator-level rules are in
``test_generation_pipeline.py``; this file pins the stage wiring: one escalation job id for
every role, a code-owned roster measured before any reference is sent, the DINO failure
being recorded and not hidden, and the plain generator client carrying no embedded enhancer.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.generation_pipeline_runtime as runtime_module
from image_correction.dino_identity_client import DinoIdentityClientError
from image_correction.generation_acceptance import candidate_request_id
from image_correction.generation_pipeline import (
    PlanOutcome,
    ResolvedSubmission,
    StageContext,
    StageFailureError,
)
from image_correction.generation_pipeline_runtime import (
    FailedDinoClient,
    GeneratorClients,
    ProductionGenerationStages,
    Utf8UpperBoundBudget,
)
from image_correction.generation_planning import GenerationPlanningError
from image_correction.generation_registry import GeminiGeneratorSettings, GenerationCall
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.prompt_enhancement import EnhancementResult
from image_correction.requirement_ledger import (
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerProviderError,
    PlannerSourceImageMissingError,
)
from tests.config_factories import gemini_generator_payload
from tests.unit.generation_acceptance_doubles import (
    PROMPT_TAGS,
    ScriptedJudge,
    ScriptedTransport,
    generation_candidate,
    png_bytes,
    real_verifier,
    reference_item,
    tags_ledger,
)
from tests.unit.generation_pipeline_doubles import GENERATOR, pipeline_settings
from tests.unit.generation_retrieval_doubles import reference_record
from tests.unit.test_generation_retrieval import PLANNER

JOB = "gen-0123456789abcdef01234567"
NOW = datetime(2026, 10, 10, tzinfo=UTC)


def enabled_references(settings: Any, generator_id: str = GENERATOR) -> Any:
    client = settings.generators[generator_id].client
    block = client.reference_generation.model_copy(update={"enabled": True})
    patched = client.model_copy(update={"reference_generation": block})
    generator = settings.generators[generator_id].model_copy(update={"client": patched})
    return settings.model_copy(
        update={"generators": {**settings.generators, generator_id: generator}}
    )


class FakeEnhancer:
    def __init__(
        self, mode: str = "caller_or_vlm", result: EnhancementResult | None = None
    ) -> None:
        self.mode = mode
        self.result = result or EnhancementResult(None, {"reason": "fallback"})
        self.calls: list[dict[str, Any]] = []
        self.closed = 0

    async def enhance(self, original: str, **kwargs: Any) -> EnhancementResult:
        self.calls.append({"original": original, **kwargs})
        return self.result

    async def close(self) -> None:
        self.closed += 1


class FakeText:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    async def generate(self, prompt: str, **fields: Any) -> dict[str, Any]:
        self.calls.append((prompt, fields))
        return delivery(fields)

    async def close(self) -> None:
        self.closed = True


class FakeReference(FakeText):
    async def generate(self, prompt: str, references: Any = (), **fields: Any) -> dict[str, Any]:
        self.calls.append((prompt, {"references": tuple(references), **fields}))
        return delivery(fields)


def delivery(fields: Mapping[str, Any]) -> dict[str, Any]:
    import hashlib

    images = tuple(png_bytes("red", (8, 6 + index)) for index in range(fields["n"]))
    return {
        "request": {"seed": fields["seed"]},
        "identity": {"model": "m"},
        "images": images,
        "image_sha256s": tuple(hashlib.sha256(item).hexdigest() for item in images),
    }


def stages(
    *,
    settings: Any = None,
    enhancer: Any = None,
    text: FakeText | None = None,
    reference: FakeReference | None = None,
    dino: Any = lambda: None,
    judge: Any = None,
    transport: ScriptedTransport | None = None,
    planner: Any = None,
) -> tuple[ProductionGenerationStages, FakeText, FakeReference]:
    text = text or FakeText()
    reference = reference or FakeReference()
    chosen = settings or enabled_references(pipeline_settings())
    built = ProductionGenerationStages(
        settings=chosen,
        planner_settings=PLANNER,
        planner=object() if planner is None else planner,
        enhancer=enhancer,
        clients=lambda _generator: GeneratorClients(text, reference),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(transport or ScriptedTransport()),
        judge=judge,
        dino_factory=dino,
    )
    return built, text, reference


def context(
    prompt: str = PROMPT_TAGS, enhanced: str | None = None, generator: str = GENERATOR
) -> StageContext:
    return StageContext(
        job_id=JOB,
        submission=ResolvedSubmission(prompt, enhanced, 1, generator, None, False),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )


def ledger_with_planner() -> Any:
    _, ledger = tags_ledger()
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="qwen-planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
    )
    return ledger.model_copy(update={"planner_attempts": (attempt,)})


# --- facts -------------------------------------------------------------------------------


def test_a_gemini_registry_entry_is_unavailable_to_the_pipeline_stages() -> None:
    # INT-GENPIPE-FIX: config load refuses it; the stage guard is the second wall.
    gemini = GeminiGeneratorSettings.model_validate(gemini_generator_payload())
    base = enabled_references(pipeline_settings())
    generators = {**base.generators, "gemini": gemini}
    built, _, _ = stages(settings=base.model_copy(update={"generators": generators}))
    with pytest.raises(StageFailureError) as refused:
        built.limits("gemini")
    assert refused.value.code == "generator_unavailable"


def test_limits_come_from_the_generator_settings_not_from_a_default() -> None:
    settings = enabled_references(pipeline_settings())
    built, _, _ = stages(settings=settings)
    limits = built.limits(GENERATOR)
    client = settings.generators[GENERATOR].client
    assert limits.reference_limit == client.reference_generation.max_reference_images == 4
    assert limits.candidate_max_pixels == client.request.max_pixels
    assert limits.reference_max_pixels == client.reference_generation.max_reference_pixels
    assert dict(limits.identity) == client.identity
    # Without the capability the limit is zero (the retrieval then caps the references).
    plain, _, _ = stages(settings=pipeline_settings())
    assert plain.limits(GENERATOR).reference_limit == 0


@given(st.text(max_size=200), st.integers(min_value=1, max_value=4096))
def test_the_budget_counts_utf8_bytes_an_upper_bound_of_tokens(text: str, limit: int) -> None:
    budget = Utf8UpperBoundBudget({"model": "m"}, limit)
    assert budget.count(text) == len(text.encode("utf-8")) >= len(text)
    assert budget.limit == limit and budget.identity == {"model": "m"}


# --- planning (ES-01, FT-26, FT-27) ----------------------------------------------------------


@pytest.mark.asyncio
async def test_es01_every_planner_call_carries_the_job_id_as_the_escalation_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []

    async def plan_generation_prompt(_service: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return ledger_with_planner()

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", plan_generation_prompt)
    built, _, _ = stages()
    outcome = await built.plan(context())
    assert seen == [
        {
            "request_id": JOB,
            "original_prompt": PROMPT_TAGS,
            "allow_cloud": False,
            "escalation_job_id": JOB,
        }
    ]
    assert (outcome.planner_provider_id, outcome.planner_model_id) == ("qwen", "qwen-planner")
    assert outcome.keyword_set is None  # retrieval mode is off in the committed profile


@pytest.mark.asyncio
async def test_a_tag_style_prompt_is_planned_by_the_model_and_names_its_planner() -> None:
    """Decision 247 (R-244): the planner-less shortcut would leave no identity and fail the job."""

    from tests.unit.test_generation_planner import EchoProvider
    from tests.unit.test_generation_planner import make_service as planner_service

    provider = EchoProvider()
    built, _, _ = stages(planner=planner_service(provider))
    outcome = await built.plan(context(PROMPT_TAGS))
    assert provider.calls and provider.original_texts[0] == PROMPT_TAGS
    assert (outcome.planner_provider_id, outcome.planner_model_id) == (
        provider.descriptor.provider_id,
        provider.descriptor.model_id,
    )


@pytest.mark.asyncio
async def test_a_ledger_without_a_successful_planner_attempt_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def structured(_service: Any, **_kwargs: Any) -> Any:
        return tags_ledger()[1]  # the structured shortcut records no model attempt

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", structured)
    built, _, _ = stages()
    with pytest.raises(StageFailureError) as raised:
        await built.plan(context())
    assert raised.value.code == "planner_identity_missing"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (GenerationPlanningError("x"), "ledger_binding_mismatch"),
        (PlannerSourceImageMissingError("x"), "planner_source_image_misconfigured"),
        (PlannerBusyError("x"), "planner_busy"),
        (PlannerProviderError("x"), "planner_unavailable"),
        (ValueError("x"), "planner_request_invalid"),
    ],
)
@pytest.mark.asyncio
async def test_planner_errors_map_to_fixed_failure_codes(
    monkeypatch: pytest.MonkeyPatch, error: Exception, code: str
) -> None:
    async def failing(_service: Any, **_kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", failing)
    built, _, _ = stages()
    with pytest.raises(StageFailureError) as raised:
        await built.plan(context())
    assert raised.value.code == code


# --- prompt and roster (FT-10, FT-12, ES-01, Q-2) -------------------------------------------


def references_and_images(count: int = 2) -> tuple[tuple[Any, ...], dict[str, bytes]]:
    import hashlib

    records = []
    images: dict[str, bytes] = {}
    for index in range(1, count + 1):
        data = png_bytes(("red", "green", "blue")[index - 1], (8, 6))
        blob = hashlib.sha256(data).hexdigest()
        records.append(reference_record(index, f"hat{index}").model_copy(update={"blob_id": blob}))
        images[blob] = data
    return tuple(records), images


@pytest.mark.asyncio
async def test_no_references_and_no_enhancer_keep_the_plain_prompt() -> None:
    built, _, _ = stages()
    outcome = await built.prepare_prompt(context(), tags_plan(), (), {})
    assert outcome.generator_prompt == PROMPT_TAGS and not outcome.send_references
    assert outcome.cap_reasons == () and outcome.enhanced_prompt is None


def tags_plan() -> PlanOutcome:
    return PlanOutcome(ledger_with_planner(), None, "qwen", "qwen-planner")


@pytest.mark.asyncio
async def test_the_roster_is_appended_by_code_and_measured_before_references_are_sent() -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    assert outcome.send_references and outcome.cap_reasons == ()
    lines = outcome.generator_prompt.splitlines()
    assert lines[0] == PROMPT_TAGS and lines[1:] == [
        "Image 1 shows the hat1.",
        "Image 2 shows the hat2.",
    ]


@pytest.mark.asyncio
async def test_ft10_a_prompt_that_names_an_image_index_drops_the_references_and_caps() -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    outcome = await built.prepare_prompt(
        context("entity:hat, put it in image 2"), tags_plan(), records, images
    )
    assert (
        not outcome.send_references and outcome.generator_prompt == "entity:hat, put it in image 2"
    )
    assert outcome.cap_reasons == ("prompt_image_index_conflict",)


@pytest.mark.asyncio
async def test_ft12_a_roster_over_the_generator_budget_drops_the_references_and_caps() -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    long_prompt = "entity:hat, " + "x" * 600  # the committed FLUX limit is 512 tokens
    outcome = await built.prepare_prompt(context(long_prompt), tags_plan(), records, images)
    assert not outcome.send_references and outcome.generator_prompt == long_prompt
    assert outcome.cap_reasons == ("roster_over_budget",)


# ``None``: an enhancer that did not measure the composed prompt is never trusted to fit.
@pytest.mark.parametrize("fits", [True, False, None])
@pytest.mark.asyncio
async def test_the_enhancer_gets_the_job_id_the_family_and_the_reference_images(
    fits: bool | None,
) -> None:
    lineage = {
        "reason": "accepted",
        "composed_prompt_fits": fits,
        "reference_images": [{"order": 1}, {"order": 2}],
    }
    enhancer = FakeEnhancer(result=EnhancementResult("a better horse", lineage))
    built, _, _ = stages(enhancer=enhancer)
    records, images = references_and_images()
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    call = enhancer.calls[0]
    assert call["escalation_job_id"] == JOB and call["generator_family"] == "flux2"
    assert call["request_id"] == f"{JOB}-enh" and call["original"] == PROMPT_TAGS
    assert [item.label for item in call["references"]] == ["hat1", "hat2"]
    assert outcome.enhancer_saw == (1, 2) and outcome.enhanced_prompt == "a better horse"
    assert outcome.send_references is (fits is True)
    assert outcome.cap_reasons == (() if fits is True else ("roster_over_budget",))
    assert outcome.generator_prompt.startswith("a better horse")
    assert ("Image 1 shows" in outcome.generator_prompt) is (fits is True)


@pytest.mark.asyncio
async def test_an_enhancer_in_off_mode_is_never_called() -> None:
    enhancer = FakeEnhancer(mode="off")
    built, _, _ = stages(enhancer=enhancer)
    await built.prepare_prompt(context(), tags_plan(), (), {})
    assert enhancer.calls == []


@pytest.mark.asyncio
async def test_a_qwen_generator_uses_its_own_family_and_roster_style() -> None:
    settings = enabled_references(pipeline_settings(), "qwen-image-2.1")
    settings = settings.model_copy(update={"default_generator": "qwen-image-2.1"})
    enhancer = FakeEnhancer(result=EnhancementResult(None, {"reason": "x"}))
    built, _, _ = stages(settings=settings, enhancer=enhancer)
    records, images = references_and_images(1)
    outcome = await built.prepare_prompt(
        context(generator="qwen-image-2.1"), tags_plan(), records, images
    )
    assert enhancer.calls[0]["generator_family"] == "qwen_image"
    assert outcome.generator_prompt.splitlines()[1] == "<image1> shows the hat1."


# --- generation (CL-13, CL-15) -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_call_with_references_uses_the_reference_client_in_send_order() -> None:
    built, text, reference = stages()
    chunk = await built.generate_call(
        context(), GenerationCall(seed=7, n=2), "prompt", (b"one", b"two")
    )
    assert text.calls == []
    prompt, fields = reference.calls[0]
    assert prompt == "prompt" and fields["references"] == (b"one", b"two")
    assert (fields["n"], fields["seed"], fields["size"]) == (2, 7, "1024x1024")
    assert chunk.seeds == (7, 8) and len(chunk.images) == 2 and len(chunk.sha256s) == 2


@pytest.mark.asyncio
async def test_a_text_call_uses_the_plain_client_and_never_the_reference_client() -> None:
    built, text, reference = stages()
    await built.generate_call(context(), GenerationCall(seed=3, n=1), "prompt", ())
    assert reference.calls == [] and text.calls[0][1] == {
        "size": "1024x1024",
        "n": 1,
        "seed": 3,
    }


@pytest.mark.asyncio
async def test_references_without_the_capability_fail_closed() -> None:
    text = FakeText()
    built = ProductionGenerationStages(
        settings=pipeline_settings(),
        planner_settings=PLANNER,
        planner=object(),  # type: ignore[arg-type]
        enhancer=None,
        clients=lambda _g: GeneratorClients(text, None),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
    )
    with pytest.raises(StageFailureError) as raised:
        await built.generate_call(context(), GenerationCall(seed=1, n=1), "p", (b"x",))
    assert raised.value.code == "reference_generation_unavailable"
    assert text.calls == []


@pytest.mark.asyncio
async def test_clients_are_built_once_per_generator_and_closed_with_the_stages() -> None:
    built_for: list[str] = []
    text, reference = FakeText(), FakeReference()

    def factory(generator_id: str) -> GeneratorClients:
        built_for.append(generator_id)
        return GeneratorClients(text, reference)  # type: ignore[arg-type]

    enhancer = FakeEnhancer()
    built = ProductionGenerationStages(
        settings=enabled_references(pipeline_settings()),
        planner_settings=PLANNER,
        planner=object(),  # type: ignore[arg-type]
        enhancer=enhancer,  # type: ignore[arg-type]
        clients=factory,
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
    )
    for _ in range(2):
        await built.generate_call(context(), GenerationCall(seed=1, n=1), "p", ())
    assert built_for == [GENERATOR]
    await built.release(JOB)
    assert enhancer.closed == 1
    await built.aclose()
    assert text.closed and reference.closed and enhancer.closed == 2


def test_cl15_the_plain_generator_client_is_built_without_an_embedded_enhancer() -> None:
    source = inspect.getsource(runtime_module.build_production_stages)
    assert "with_enhancer=False" in source
    assert "with_enhancer" in inspect.signature(AsyncImageGenerationClient.from_resolved).parameters


# --- acceptance (CL-07 .. CL-09, DL-02) ---------------------------------------------------------


def acceptance_inputs() -> tuple[Any, ...]:
    candidates = (generation_candidate(0, "red"),)
    _, ledger = tags_ledger()
    references = (reference_item("R1", "blue", [ledger.requirements[0].id]),)
    return candidates, references, ledger


async def run_accept(built: ProductionGenerationStages, *, with_references: bool = True) -> Any:
    candidates, references, ledger = acceptance_inputs()
    plan = PlanOutcome(ledger, None, "qwen", "qwen-planner")
    ctx = StageContext(
        job_id=candidate_request_id("gen-job-1", 0).rsplit("-c", 1)[0],
        submission=ResolvedSubmission(PROMPT_TAGS, None, 1, GENERATOR, None, False),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )
    return await built.accept(
        ctx,
        plan,
        candidates=candidates,
        references=references if with_references else (),
        cap_reasons=(),
    )


@pytest.mark.asyncio
async def test_cl08_a_dino_factory_failure_is_unavailable_never_not_configured() -> None:
    def broken() -> Any:
        raise DinoIdentityClientError("service_key_unavailable")

    built, _, _ = stages(dino=broken, judge=ScriptedJudge())
    result = await run_accept(built)
    assert result.best.dino.status == "unavailable"
    assert result.best.dino.cause == "service_key_unavailable"

    def exploding() -> Any:
        raise RuntimeError("secret file path")

    other, _, _ = stages(dino=exploding, judge=ScriptedJudge())
    metric = (await run_accept(other)).best.dino
    assert (metric.status, metric.cause) == ("unavailable", "client_setup_failed")
    assert "secret" not in repr(metric)


@pytest.mark.asyncio
async def test_cl09_an_absent_dino_client_is_not_configured() -> None:
    built, _, _ = stages(dino=lambda: None, judge=ScriptedJudge())
    assert (await run_accept(built)).best.dino.status == "not_configured"


@pytest.mark.asyncio
async def test_cl07_the_dino_client_is_requested_for_each_acceptance() -> None:
    built_clients: list[int] = []

    def factory() -> Any:
        built_clients.append(1)
        return FailedDinoClient("dino_down")

    built, _, _ = stages(dino=factory, judge=ScriptedJudge())
    await run_accept(built)
    await run_accept(built)
    assert len(built_clients) == 2


def test_a_failed_dino_client_has_no_settings_and_reports_its_code() -> None:
    client = FailedDinoClient("dino_down")
    assert "dino_down" in repr(client)
    with pytest.raises(DinoIdentityClientError) as raised:
        asyncio.run(client.embed([]))
    assert raised.value.code == "dino_down"


@pytest.mark.asyncio
async def test_dl02_acceptance_gets_the_job_deadline_and_the_configured_judge_bounds() -> None:
    judge = ScriptedJudge()
    built, _, _ = stages(judge=judge)
    await run_accept(built)
    assert judge.calls and len(judge.calls[0]["images"]) >= 2
    settings = built._settings.acceptance
    assert settings.max_identity_references_per_call == 4


# --- retrieval passthrough ------------------------------------------------------------------------


def test_retrieval_passes_the_job_id_the_cancel_flag_and_never_a_cloud_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def retrieve(keyword_set: Any, **kwargs: Any) -> str:
        seen.update(kwargs, keyword_set=keyword_set)
        return "outcome"

    monkeypatch.setattr(runtime_module, "retrieve_generation_references", retrieve)
    built, _, _ = stages()
    plan = PlanOutcome(ledger_with_planner(), "keywords", "qwen", "m")  # type: ignore[arg-type]
    result = built.retrieve(context(), plan, now=NOW, horizon=NOW, generator_max_reference_images=4)
    assert result == "outcome" and seen["job_id"] == JOB
    assert seen["cloud_route"] is False and seen["generator_max_reference_images"] == 4
    assert seen["cancelled"]() is False and seen["keyword_set"] == "keywords"
    with pytest.raises(StageFailureError):
        built.retrieve(
            context(),
            PlanOutcome(ledger_with_planner(), None, "q", "m"),
            now=NOW,
            horizon=NOW,
            generator_max_reference_images=4,
        )
