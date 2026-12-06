"""The generation pipeline with the merged VLM step: plan, verdicts, prompt (R3-MERGED-VLM M3a).

Pre-mortem attack classes 2, 4 and 6 on the generation path and examples 3 to 7 of the
catalogue. The planner of the stages is ``object()``: a merged plan is the only way these jobs get
a ledger. Every reply comes from the labelled ``MergedVlmDouble``; the enhancer is a recording
double or the real ``PromptEnhancer`` over a labelled VLM lease; nothing is live evidence.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.generation_pipeline_runtime as runtime_module
from image_correction.config import MergedVlmSettings
from image_correction.deliverable_label import (
    LABEL_PASSED,
    edit_label_for,
    generation_label_for,
)
from image_correction.generation_jobs import ARTIFACT_KINDS, PURGED_KINDS, GenerationJobState
from image_correction.generation_pipeline import PlanOutcome
from image_correction.generation_pipeline_runtime import (
    MERGED_STATE_NOT_RESTORED,
    GeneratorClients,
    ProductionGenerationStages,
    merged_generation_step,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_references import MERGED_VLM_UNAVAILABLE
from image_correction.generation_retrieval import GenerationRetrievalOutcome
from image_correction.merged_concept_evidence import target_outcome
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_generation import (
    REFERENCE_TEXT_LEAK,
    MergedGenerationPlan,
    MergedGenerationStep,
)
from image_correction.merged_vlm_references import ConceptBinding, build_merged_evidence
from image_correction.merged_vlm_service import MergedVlmService
from image_correction.prompt_enhancement import EnhancementResult
from image_correction.requirement_ledger import LedgerStatus
from image_correction.requirement_planner import PlannerBusyError
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.support.model_text import reading_job
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import FakeClient, message
from tests.unit.edit_model_check_support import planner_reply
from tests.unit.generation_acceptance_doubles import (
    PROMPT_TAGS,
    ScriptedTransport,
    real_verifier,
    tags_ledger,
)
from tests.unit.generation_budget_doubles import word_budget_factory
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.merged_vlm_escalation_doubles import reply_for_payload
from tests.unit.merged_vlm_service_doubles import (
    DESCRIPTOR,
    FAST,
    SETTINGS,
    TARGET,
    ConceptSourceDouble,
    TransportDouble,
    fast_planning,
    natural,
    oracle,
    service_for,
)
from tests.unit.test_claude_merged_escalation import rows, stack
from tests.unit.test_generation_enhancement import GenHarness
from tests.unit.test_generation_pipeline_failures import finished
from tests.unit.test_generation_pipeline_runtime import (
    JOB,
    FakeEnhancer,
    FakeReference,
    FakeText,
    context,
    enabled_references,
    references_and_images,
    stages,
)
from tests.unit.test_generation_planner import EchoProvider
from tests.unit.test_generation_planner import make_service as planner_service
from tests.unit.test_generation_reference_verification import PAIR, retrieved
from tests.unit.test_generation_retrieval import PLANNER

NOW = datetime(2026, 10, 10, tzinfo=UTC)
CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")
HAT = RetrievedConcept("hat_c", "Hat", "A felt hat.")
GOLD: dict[str, str] = {}


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _plan(*spans: str) -> dict[str, Any]:
    """Explicit labelled model obligations over segment 0; no width-based coverage."""

    return {
        "coverage_complete": True,
        "requirements": [
            {"atomic": True, "segment": 0, "excerpt": span, "kind": "entity"} for span in spans
        ],
        "non_visual": [],
        "source_selectors": [],
    }


TAG_PLAN = _plan("entity:horse", "attribute:brown mane", "negative:spoon", "attribute:black fur")


def merged_stages(
    transport: TransportDouble,
    *,
    candidate_check: str = "structured_only",
    enhancer: Any = None,
    planning: Any = None,
    service: MergedVlmService | None = None,
    **updates: Any,
) -> tuple[ProductionGenerationStages, MergedGenerationStep]:
    if service is None:
        service = service_for(
            transport, planning=planning or fast_planning(), **{**FAST, **updates}
        )
    step = MergedGenerationStep(
        service=service,
        candidate_check=candidate_check,  # type: ignore[arg-type]
        leak_min_span_bytes=24,
    )
    chosen = enabled_references(pipeline_settings())
    built = ProductionGenerationStages(
        settings=chosen,
        planner_settings=PLANNER,
        planner=object(),
        enhancer=enhancer,
        clients=lambda _generator: GeneratorClients(FakeText(), FakeReference()),
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(chosen),
        merged=step,
    )
    return built, step


# ----------------------------------------------------------------------------- plan stage


def test_the_merged_call_plans_the_job_and_the_planner_is_never_used() -> None:
    transport = TransportDouble(default=oracle(GOLD, prompt="a red cat on a mat"))
    built, _step = merged_stages(transport)

    outcome = _run(built.plan(context("a red cat")))

    assert outcome.merged is not None and is_trusted_generation_ledger(outcome.ledger)
    assert (outcome.planner_provider_id, outcome.planner_model_id) == (
        DESCRIPTOR.provider_id,
        DESCRIPTOR.model_id,
    )
    record = outcome.merged.record()
    assert record["status"] == "applied" and record["failure"] is None
    assert (record["plan_requested"], record["ledger_trusted"], record["attempts"]) == (
        True,
        True,
        1,
    )
    assert (record["route"], record["model"], record["concepts"]) == ("local", "qwen35-2b", 0)
    assert len(record["reply_sha256s"]) == 1 and record["seconds"] >= 0
    # Payload-free: no model-written text reaches the record.
    assert "red cat on a mat" not in repr(record)
    assert transport.owners == [JOB]


def test_a_failed_merged_call_is_an_untrusted_ledger_and_a_recorded_failure() -> None:
    built, _step = merged_stages(TransportDouble(default=MergedVlmDouble.outage()))

    outcome = _run(built.plan(context("a red cat")))

    assert outcome.merged is not None and not is_trusted_generation_ledger(outcome.ledger)
    assert outcome.ledger.status is not LedgerStatus.COMPLETE
    record = outcome.merged.record()
    assert record["status"] == "unavailable" and record["failure"] == "provider_failure"
    assert (record["plan_requested"], record["ledger_trusted"]) == (True, False)
    assert outcome.merged.candidate_prompt is None
    assert outcome.merged.fallback_reason == MERGED_VLM_UNAVAILABLE


def test_a_tag_style_prompt_has_no_planner_less_shortcut_in_the_merged_stage() -> None:
    # Decision 247: a tag prompt is planned by the model too, so an outage leaves it untrusted.
    built, _step = merged_stages(TransportDouble(default=MergedVlmDouble.outage()))

    outcome = _run(built.plan(context(PROMPT_TAGS)))

    assert outcome.merged is not None and not is_trusted_generation_ledger(outcome.ledger)
    record = outcome.merged.record()
    assert (record["plan_requested"], record["ledger_trusted"]) == (True, False)
    assert record["status"] == "unavailable" and record["failure"] == "provider_failure"


@pytest.mark.parametrize(
    ("setup", "code"),
    [("invalid_input", "planner_request_invalid"), ("busy", "planner_busy")],
)
def test_merged_planning_errors_map_to_the_fixed_failure_codes(setup: str, code: str) -> None:
    from image_correction.generation_pipeline import StageFailureError

    built, step = merged_stages(TransportDouble(default=oracle({})))

    async def refused(**_kwargs: Any) -> Any:
        if setup == "invalid_input":
            raise ValueError("labelled structural input failure")
        raise PlannerBusyError("full")

    step.plan = refused  # type: ignore[method-assign]

    with pytest.raises(StageFailureError) as raised:
        _run(built.plan(context("a red cat")))

    assert raised.value.code == code


def test_a_lone_surrogate_prompt_is_a_closed_input_refusal_in_every_mode() -> None:
    from image_correction.generation_pipeline import StageFailureError

    on, _step = merged_stages(TransportDouble(default=oracle({})))
    provider = EchoProvider(((0, "a red cat"),))
    off, _text, _reference = stages(planner=planner_service(provider))

    for built in (on, off):
        with pytest.raises(StageFailureError) as raised:
            _run(built.plan(context("a red cat \ud800")))
        assert raised.value.code == "planner_request_invalid"
    assert provider.calls == []


def test_a_ledger_that_names_another_prompt_is_refused_whatever_its_trust(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.generation_pipeline import StageFailureError

    transport = TransportDouble(default=oracle(GOLD))
    built, step = merged_stages(transport)
    real_plan = step.plan

    async def foreign(**kwargs: Any) -> MergedGenerationPlan:
        plan = await real_plan(**kwargs)
        _text, other = tags_ledger()
        return dataclasses.replace(
            plan,
            outcome=dataclasses.replace(
                plan.outcome,
                planning=plan.outcome.planning.model_copy(update={"ledger": other}),
            ),
        )

    monkeypatch.setattr(step, "plan", foreign)

    with pytest.raises(StageFailureError) as raised:
        _run(built.plan(context("a red cat")))

    assert raised.value.code == "ledger_binding_mismatch"


# ----------------------------------------------------------------------------- retrieve stage


def _retrieve(
    monkeypatch: pytest.MonkeyPatch, transport: TransportDouble, **kwargs: Any
) -> tuple[Any, Any]:
    bundle, images, _ledger = retrieved()
    built, _step = merged_stages(transport, **kwargs)

    def fake(*_args: Any, **_kwargs: Any) -> GenerationRetrievalOutcome:
        return GenerationRetrievalOutcome(bundle=bundle, images=images, service_bundle_bytes=None)

    monkeypatch.setattr(runtime_module, "retrieve_generation_references", fake)
    plan = _run(built.plan(context(PAIR)))
    # ``requested=()``: the trusted keyword judge (second reader) runs only for a requested keyword.
    plan = dataclasses.replace(
        # Labelled keyword-set double; ``admission`` is the real set's (empty) cause counts.
        plan,
        keyword_set=SimpleNamespace(
            ledger_sha256=plan.ledger.sha256,
            requested=(),
            keywords=(),
            excluded=(),
            admission=(),
            judge_candidates=(),
        ),
    )
    outcome = built.retrieve(
        context(PAIR), plan, now=NOW, horizon=NOW, generator_max_reference_images=4
    )
    return bundle, outcome.bundle


def test_model_first_planning_makes_no_claim_about_later_reference_images(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before, after = _retrieve(monkeypatch, TransportDouble(default=oracle({})))
    assert after is before
    assert after.merged_concepts is None
    # The configured image-reference verifier still owns admission after this stage.


def test_an_unavailable_call_drops_every_reference_and_caps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _before, after = _retrieve(monkeypatch, TransportDouble(default=MergedVlmDouble.outage()))

    assert after.references == ()
    assert MERGED_VLM_UNAVAILABLE in after.cap_reasons
    assert after.merged_concepts is not None and after.merged_concepts.status == "unavailable"


def test_a_resumed_plan_without_merged_state_leaves_the_bundle_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle, images, _ledger = retrieved()
    built, _step = merged_stages(TransportDouble(default=oracle(GOLD)))
    monkeypatch.setattr(
        runtime_module,
        "retrieve_generation_references",
        lambda *_a, **_k: GenerationRetrievalOutcome(
            bundle=bundle, images=images, service_bundle_bytes=None
        ),
    )
    plan = PlanOutcome(
        retrieved()[2],
        SimpleNamespace(
            ledger_sha256="0" * 64,
            requested=(),
            keywords=(),
            excluded=(),
            admission=(),
            judge_candidates=(),
        ),
        "qwen",
        "qwen-planner",
    )

    outcome = built.retrieve(
        context(PAIR), plan, now=NOW, horizon=NOW, generator_max_reference_images=4
    )

    # The stored bundle of a resumed job already holds the applied results: nothing twice.
    assert outcome.bundle is bundle


# ----------------------------------------------------------------------------- prompt stage


def _merged_plan(prompt: str = "a red cat on a mat", **options: Any) -> PlanOutcome:
    transport = TransportDouble(default=options.pop("script", oracle(GOLD, prompt=prompt)))
    built, _step = merged_stages(transport, **options)
    return _run(built.plan(context("a red cat")))


def _prompt(
    plan: PlanOutcome,
    enhancer: Any,
    *,
    enhanced: str | None = None,
    candidate_check: str = "structured_only",
    references: bool = False,
) -> tuple[Any, Any]:
    built, _step = merged_stages(
        TransportDouble(default=oracle(GOLD)), enhancer=enhancer, candidate_check=candidate_check
    )
    records, images = references_and_images() if references else ((), {})
    outcome = _run(built.prepare_prompt(context("a red cat", enhanced), plan, records, images))
    return outcome, built


@pytest.mark.parametrize("mode", ["vlm", "caller_or_vlm"])
@pytest.mark.parametrize("check", ["structured_only", "structured_then_vlm"])
def test_the_merged_prompt_replaces_the_rewrite_call_in_a_rewriting_mode(
    mode: str, check: str
) -> None:
    plan = _merged_plan()
    enhancer = FakeEnhancer(mode=mode, result=EnhancementResult("a red cat on a mat", {"r": 1}))

    outcome, _built = _prompt(plan, enhancer, candidate_check=check)

    (call,) = enhancer.calls
    assert call["merged_candidate"] == "a red cat on a mat" and call["supplied"] is None
    assert call["merged_structured_only"] is (check == "structured_only")
    assert outcome.enhanced_prompt == "a red cat on a mat"
    assert outcome.cap_reasons == ()


@pytest.mark.parametrize("mode", ["caller_supplied", "off"])
def test_a_mode_without_a_vlm_rewrite_never_takes_the_merged_prompt(mode: str) -> None:
    enhancer = FakeEnhancer(mode=mode, result=EnhancementResult(None, {"reason": "disabled"}))

    _prompt(_merged_plan(), enhancer)

    assert all(call["merged_candidate"] is None for call in enhancer.calls)


def test_a_caller_supplied_prompt_keeps_the_enhancer_path_and_the_merged_prompt_is_unused() -> None:
    enhancer = FakeEnhancer(
        mode="caller_or_vlm", result=EnhancementResult("caller text", {"reason": "ok"})
    )

    _prompt(_merged_plan(), enhancer, enhanced="caller text")

    (call,) = enhancer.calls
    assert call["supplied"] == "caller text" and call["merged_candidate"] is None


def test_candidate_rejection_falls_back_to_plain_prompt_with_cap_enhancement_unavailable() -> None:
    enhancer = FakeEnhancer(
        mode="vlm",
        result=EnhancementResult(None, {"reason": "candidate_requirements_differ"}),
    )

    outcome, _built = _prompt(_merged_plan("a red cat plus a dragon"), enhancer)

    assert outcome.enhanced_prompt is None and outcome.generator_prompt == "a red cat"
    assert outcome.cap_reasons == (runtime_module.CAP_ENHANCEMENT_UNAVAILABLE,)


@pytest.mark.asyncio
@pytest.mark.usefixtures("no_network")
@pytest.mark.parametrize("add_detail", [False, True])
@pytest.mark.parametrize("check_mode", ["structured_only", "structured_then_vlm"])
async def test_merged_generation_checks_on_the_cloud_author_once_and_compares_spans(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, add_detail: bool, check_mode: str
) -> None:
    """A Claude-authored rewrite books the check units projected for its selected mode."""
    original = "a red cat"
    candidate = f"{original}, a silver collar" if add_detail else f"{original}."

    class ScriptedClaude(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            payload = json.loads(kwargs["messages"][0]["content"][-1]["text"])
            if len(self.calls) == 1:
                return message(reply_for_payload(payload, {}, prompt=candidate))
            items = [(original, "entity")]
            if add_detail:
                items.append(("a silver collar", "entity"))
            return message(planner_reply(items, text=candidate))

    route, _, ledger, client = stack(project_tmp, ScriptedClaude())
    previewed: list[int] = []
    check_capacity = route.check_capacity

    async def record_preview(context: Any, calls: int) -> bool:
        previewed.append(calls)
        return await check_capacity(context, calls)

    monkeypatch.setattr(route, "check_capacity", record_preview)
    local = TransportDouble(default=MergedVlmDouble.outage())
    service = MergedVlmService(
        transport=local,
        settings=MergedVlmSettings.model_validate({**SETTINGS, "candidate_check": check_mode}),
        planning=fast_planning(),
        escalation=route,
        order_check=None,
        attesting_providers=("claude",),
    )
    harness = GenHarness(ledger_check="additive", role_mode="vlm")
    built, _ = merged_stages(
        local, service=service, enhancer=harness.enhancer, candidate_check=check_mode
    )
    ctx = context(original)
    ctx = dataclasses.replace(ctx, submission=dataclasses.replace(ctx.submission, allow_cloud=True))
    plan = await built.plan(ctx)
    assert plan.merged is not None and plan.merged.descriptor.provider_id == "claude"
    with reading_job(original, allow_cloud=True):
        outcome = await built.prepare_prompt(ctx, plan, (), {})

    checks = int(check_mode == "structured_then_vlm")
    assert previewed == ([1] if checks else [])
    assert len(client.calls) == len(rows(ledger)) == 1 + checks
    assert not local.text_calls and not harness.calls and harness.entered == 0
    if not checks:
        assert outcome.lineage["verification_calls"] == 0
        return
    assert [role for _, role, _ in rows(ledger)] == ["merged_vlm", "merged_vlm"]
    assert all(part["type"] == "text" for part in client.calls[1]["messages"][0]["content"])
    assert outcome.lineage["verification_calls"] == 1
    if add_detail:
        assert outcome.enhanced_prompt is None
        assert outcome.generator_prompt == original
        assert outcome.lineage["reason"] == "candidate_requirements_differ"
        assert outcome.cap_reasons == (runtime_module.CAP_ENHANCEMENT_UNAVAILABLE,)
    else:
        assert outcome.enhanced_prompt == candidate
        assert outcome.cap_reasons == ()


def test_a_failed_merged_call_makes_no_second_vlm_call_and_caps() -> None:
    plan = _merged_plan(script=MergedVlmDouble.outage())
    enhancer = FakeEnhancer(mode="vlm")

    outcome, _built = _prompt(plan, enhancer)

    assert enhancer.calls == []
    assert outcome.enhanced_prompt is None and outcome.generator_prompt == "a red cat"
    assert outcome.cap_reasons == (runtime_module.CAP_ENHANCEMENT_UNAVAILABLE,)
    assert outcome.lineage["reason"] == MERGED_VLM_UNAVAILABLE
    assert outcome.lineage["origin"] == "merged_vlm"


def test_a_resumed_job_has_no_merged_state_and_falls_back_with_the_cap() -> None:
    resumed = PlanOutcome(retrieved()[2], None, "qwen", "qwen-planner")
    enhancer = FakeEnhancer(mode="vlm")

    outcome, _built = _prompt(resumed, enhancer)

    assert enhancer.calls == []
    assert outcome.lineage["reason"] == MERGED_STATE_NOT_RESTORED
    assert outcome.cap_reasons == (runtime_module.CAP_ENHANCEMENT_UNAVAILABLE,)


def test_a_candidate_with_explicit_reference_text_never_reaches_the_enhancer() -> None:
    leak = "A red cat, a domestic cat. cat_c"
    merged = _catalogue_plan("a red cat", (CAT,), {"cat_c": "wanted"}, prompt=leak)
    plan = PlanOutcome(merged.outcome.ledger, None, "qwen", "qwen-planner", merged=merged)
    enhancer = FakeEnhancer(mode="vlm")
    outcome, _built = _prompt(plan, enhancer)
    assert merged.fallback_reason == REFERENCE_TEXT_LEAK
    assert enhancer.calls == [] and outcome.lineage["reason"] == REFERENCE_TEXT_LEAK
    assert outcome.cap_reasons == (runtime_module.CAP_ENHANCEMENT_UNAVAILABLE,)


def test_mode_off_stages_do_not_pass_a_merged_candidate_to_the_enhancer() -> None:
    enhancer = FakeEnhancer(mode="vlm", result=EnhancementResult(None, {"reason": "x"}))
    chosen = enabled_references(pipeline_settings())
    built = ProductionGenerationStages(
        settings=chosen,
        planner_settings=PLANNER,
        planner=object(),
        enhancer=enhancer,
        clients=lambda _generator: GeneratorClients(FakeText(), FakeReference()),
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(chosen),
    )
    _text, ledger = tags_ledger()

    _run(built.prepare_prompt(context(), PlanOutcome(ledger, None, "qwen", "q"), (), {}))

    (call,) = enhancer.calls
    assert call["merged_candidate"] is None and call["merged_structured_only"] is True


def test_the_real_enhancer_proves_only_an_unchanged_candidate_without_a_model_call() -> None:
    # The ledger of a merged job is the model's plan, not the tags' own structure, so a changed
    # candidate is not provable by the structured check alone: it falls back and is capped
    # (structured_then_vlm is the route that asks a model; it is covered with the harness).
    reordered = "negative:spoon, entity:horse, attribute:brown mane, attribute:black fur"
    gained = PROMPT_TAGS + ", entity:dragon sword"
    harness = GenHarness(ledger_check="strict", role_mode="vlm")
    for candidate, expected in ((PROMPT_TAGS, PROMPT_TAGS), (reordered, None), (gained, None)):
        plan = _run(
            merged_stages(
                TransportDouble(default=oracle({}, prompt=candidate, plan=TAG_PLAN)),
            )[0].plan(context(PROMPT_TAGS))
        )
        assert plan.merged is not None and plan.merged.candidate_prompt == candidate
        built, _step = merged_stages(TransportDouble(default=oracle({})), enhancer=harness.enhancer)

        with reading_job(PROMPT_TAGS):
            outcome = _run(built.prepare_prompt(context(PROMPT_TAGS), plan, (), {}))

        assert outcome.enhanced_prompt == expected
        assert outcome.lineage["origin"] == "merged_vlm"
        assert outcome.lineage["calls"] == 0 and outcome.lineage["verification_calls"] == 0
        if expected is None:
            assert outcome.lineage["reason"] == "candidate_ledger_structured_incomplete"
            assert outcome.cap_reasons == (runtime_module.CAP_ENHANCEMENT_UNAVAILABLE,)
        else:
            assert outcome.cap_reasons == ()
    assert harness.calls == [] and harness.entered == 0


# ----------------------------------------------------------------------------- assembly


def _runtime(**fields: Any) -> Any:
    return SimpleNamespace(**fields)


def _settings(**block: Any) -> Any:
    merged = {**SETTINGS, **block}
    return SimpleNamespace(merged_vlm=MergedVlmSettings.model_validate(merged))


def test_the_generation_step_requires_its_service_without_a_raw_prompt_client() -> None:
    with pytest.raises(ValueError, match="compose the merged service"):
        merged_generation_step(_settings(), _runtime(), None)
    service = service_for(TransportDouble(default=oracle({})), planning=fast_planning(), **FAST)
    assert merged_generation_step(_settings(), _runtime(merged_service=service), None) is not None


def test_the_generation_step_follows_the_profile_mode_and_candidate_check() -> None:
    service = service_for(TransportDouble(default=oracle({})), planning=fast_planning(), **FAST)
    runtime = _runtime(merged_service=service, merged_concept_source=ConceptSourceDouble())

    assert merged_generation_step(_settings(mode="off"), runtime, None) is None
    assert merged_generation_step(SimpleNamespace(merged_vlm=None), runtime, None) is None
    only = merged_generation_step(_settings(), runtime, None)
    assert only is not None and only.structured_only is True and only.service is service
    with pytest.raises(ValueError, match="structured_then_vlm needs a configured prompt enhancer"):
        merged_generation_step(_settings(candidate_check="structured_then_vlm"), runtime, None)
    enhancer_without_local_lease = SimpleNamespace(can_check_with_vlm=False)
    then = merged_generation_step(
        _settings(candidate_check="structured_then_vlm"),
        runtime,
        enhancer_without_local_lease,  # type: ignore[arg-type]
    )
    assert then is not None and then.structured_only is False


def test_the_generation_step_reads_the_leak_span_from_the_profile() -> None:
    concept = RetrievedConcept("fox_c", "Fox", "A red fox with a bushy tail, seen at dusk.")
    copy = "a photo. A red fox with a bushy tail, seen at dusk."

    def judged(span: int) -> str | None:
        service = service_for(TransportDouble(default=oracle({})), planning=fast_planning(), **FAST)
        step = merged_generation_step(
            _settings(reference_leak_min_span_bytes=span), _runtime(merged_service=service), None
        )
        assert step is not None
        plan = _catalogue_plan(
            "a fox",
            (concept,),
            {"fox_c": "wanted"},
            prompt=copy,
            leak_span=step._leak_min_span_bytes,
        )
        return plan.candidate_prompt

    assert judged(24) is None
    assert judged(1000) == copy


# ----------------------------------------------------------------------------- job record


async def _job_plan(transport: TransportDouble, text: str = PROMPT_TAGS) -> MergedGenerationPlan:
    built, _step = merged_stages(transport)
    plan = await built.plan(context(text))
    assert plan.merged is not None
    return plan.merged


@pytest.mark.asyncio
async def test_the_job_record_keeps_the_stage_observation_and_the_received_reply(
    tmp_path: Path,
) -> None:
    merged = await _job_plan(TransportDouble(default=oracle({}, prompt=PROMPT_TAGS, plan=TAG_PLAN)))
    settings = pipeline_settings()
    stages = ScriptedStages(settings)
    _text, ledger = tags_ledger()
    stages.plan_override = PlanOutcome(ledger, None, "qwen", "qwen-planner", merged=merged)
    service, _, store = make_service(tmp_path, stages, settings=settings)

    job = await finished(service)

    assert job.state is GenerationJobState.COMPLETED, job.record
    assert job.record["merged_vlm"] == merged.record()
    (artifact,) = store.artifacts(job.job_id, "merged_reply")
    data, _meta = store.read_artifact(job.job_id, "merged_reply", artifact.ordinal)
    assert data.decode("utf-8") == merged.call.replies[0].content
    assert "merged_reply" in ARTIFACT_KINDS and "merged_reply" in PURGED_KINDS
    await service.aclose()


@pytest.mark.asyncio
async def test_model_first_stage_has_no_pre_intent_retrieval_observation() -> None:
    transport = TransportDouble(default=oracle({}, prompt=PROMPT_TAGS, plan=TAG_PLAN))
    built, step = merged_stages(transport)
    plan = await built.plan(context(PROMPT_TAGS))
    assert plan.merged is not None and plan.merged.retrieval is None
    assert not hasattr(step, "_concepts")
    assert plan.merged.call.rendered.request.concepts == ()
    assert "retrieval" not in plan.merged.record()


@pytest.mark.asyncio
async def test_unshown_catalogue_verdict_cannot_attest_a_model_first_plan() -> None:
    baseline = oracle({}, prompt=PROMPT_TAGS, plan=TAG_PLAN)

    def injected(rendered: Any) -> str:
        payload = json.loads(baseline(rendered))
        payload["concepts"].append(
            {"concept_id": "unshown", "verdict": "wanted", "reason": "labelled injection"}
        )
        return json.dumps(payload)

    transport = TransportDouble(default=injected)
    built, _step = merged_stages(transport)
    outcome = await built.plan(context(PROMPT_TAGS))
    assert outcome.merged is not None and outcome.merged.call.reply is None
    assert not is_trusted_generation_ledger(outcome.ledger)
    assert outcome.merged.record()["status"] == "unavailable"


@pytest.mark.asyncio
async def test_a_job_without_the_merged_step_has_no_merged_record_and_no_artifact(
    tmp_path: Path,
) -> None:
    service, _stages, store = make_service(tmp_path)

    job = await finished(service)

    assert "merged_vlm" not in job.record and store.artifacts(job.job_id, "merged_reply") == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_failed_merged_call_is_recorded_on_the_job_without_its_reply(
    tmp_path: Path,
) -> None:
    merged = await _job_plan(TransportDouble(default=MergedVlmDouble.outage()))
    settings = pipeline_settings()
    stages = ScriptedStages(settings)
    _text, ledger = tags_ledger()
    stages.plan_override = PlanOutcome(ledger, None, "qwen", "qwen-planner", merged=merged)
    service, _, store = make_service(tmp_path, stages, settings=settings)

    job = await finished(service)

    # The scripted plan stands in for a trusted ledger; the observation is the merged call's own.
    assert job.record["merged_vlm"] == merged.record()
    assert job.record["merged_vlm"]["status"] == "unavailable"
    assert job.record["merged_vlm"]["failure"] == "provider_failure"
    assert job.record["merged_vlm"]["reply_sha256s"] == []
    assert store.artifacts(job.job_id, "merged_reply") == ()
    await service.aclose()


# ----------------------------------------------------------------------------- examples 3 to 7


def _example(
    text: str,
    spans: tuple[str, ...],
    concepts: tuple[RetrievedConcept, ...],
    gold: dict[str, str],
    rule_net: dict[str, str] | None = None,
) -> tuple[dict[str, bool], Any, MergedGenerationPlan]:
    """Exercise the shared contract with an explicit catalogue and labelled model reply."""

    merged = _catalogue_plan(text, tuple(concepts), gold, plan=_plan(*spans) if spans else None)
    assert is_trusted_generation_ledger(merged.outcome.ledger), text
    evidence = build_merged_evidence(
        merged.call,
        rule_net=rule_net or {},
        binding=ConceptBinding({item.concept_id: (f"t-{item.concept_id}",) for item in concepts}),
        ledger_sha256=merged.outcome.ledger.sha256,
    )
    return {row.concept_id: row.keep for row in evidence.rows}, evidence, merged


def test_example_3_generate_english_synonym_keeps_the_reference() -> None:
    kept, evidence, merged = _example(
        "A bowl of beef noodle soup at a Hanoi street stall, early morning",
        ("A bowl of", "beef noodle soup", "at a Hanoi", "street stall", "early morning"),
        (RetrievedConcept("pho_bo", "Pho bo", "Beef noodle soup of Hanoi."),),
        {"pho_bo": "wanted"},
    )

    assert kept == {"pho_bo": True} and evidence.status != "unavailable"
    assert merged.record()["status"] == "applied"


def test_example_4_generate_negation_drops_the_unmentioned_distractor_without_a_cap() -> None:
    kept, evidence, _merged = _example(
        "Ha Long Bay without any boats, foggy morning",
        ("Ha Long Bay", "without any boats", "foggy morning"),
        (
            RetrievedConcept("Vinh_ha_long", "Vinh Ha Long", "Ha Long Bay."),
            RetrievedConcept("Hon_trong_mai", "Hon Trong Mai", "A rock islet."),
        ),
        {"Vinh_ha_long": "wanted", "Hon_trong_mai": "unclear"},
    )

    assert kept == {"Vinh_ha_long": True, "Hon_trong_mai": False}
    unclear = next(row for row in evidence.rows if row.concept_id == "Hon_trong_mai")
    assert unclear.drop_code == "vlm_unclear"
    assert target_outcome("t-Hon_trong_mai", evidence) == "unclear"


def test_example_5_generate_vietnamese_ambiguity_drops_the_unclear_concept() -> None:
    kept, _evidence, _merged = _example(
        "Phở bò, chua hành",
        (),
        (RetrievedConcept("c1", "Pho bo"), RetrievedConcept("c2", "Hanh")),
        {"c1": "wanted", "c2": "unclear"},
    )

    assert kept == {"c1": True, "c2": False}


def test_example_6_generate_thai_replacement_drops_the_replaced_concept() -> None:
    kept, evidence, _merged = _example(
        "ไม่เอาแมว เอาหมา",
        (),
        (RetrievedConcept("c1", "Cat"), RetrievedConcept("c2", "Dog")),
        {"c1": "excluded", "c2": "wanted"},
        rule_net={"c1": "ledger_negative"},
    )

    assert kept == {"c1": False, "c2": True}
    assert next(row for row in evidence.rows if row.concept_id == "c1").drop_code == "both_excluded"


def test_example_7_generate_chinese_keeps_two_and_drops_the_sibling_tunics() -> None:
    kept, _evidence, _merged = _example(
        "一个穿着越南五身袄的男人正在吃牛肉河粉",
        ("一个", "穿着", "越南五身", "袄的", "男人", "正在吃", "牛肉河粉"),
        (
            RetrievedConcept("ao_ngu_than_nam", "Ao ngu than nam"),
            RetrievedConcept("ao_ngu_than_nu", "Ao ngu than nu"),
            RetrievedConcept("pho_bo", "Pho bo"),
            RetrievedConcept("ao_tu_than", "Ao tu than"),
        ),
        {
            "ao_ngu_than_nam": "wanted",
            "ao_ngu_than_nu": "unclear",
            "pho_bo": "wanted",
            "ao_tu_than": "unclear",
        },
    )

    assert kept == {
        "ao_ngu_than_nam": True,
        "ao_ngu_than_nu": False,
        "pho_bo": True,
        "ao_tu_than": False,
    }


def test_the_japanese_twin_of_example_7_behaves_identically() -> None:
    kept, _evidence, _merged = _example(
        "ベトナムの五身袄を着た男が牛肉のフォーを食べている",
        ("ベトナムの", "五身袄を", "着た男が", "牛肉の", "フォーを", "食べている"),
        (
            RetrievedConcept("ao_ngu_than_nam", "Ao ngu than nam"),
            RetrievedConcept("ao_tu_than", "Ao tu than"),
        ),
        {"ao_ngu_than_nam": "wanted", "ao_tu_than": "unclear"},
    )

    assert kept == {"ao_ngu_than_nam": True, "ao_tu_than": False}


# ----------------------------------------------------------------------------- labels, property 6

CAP_TOKENS = [
    "ledger_untrusted",
    "enhancement_unavailable",
    "merged_vlm_unavailable",
    "auto_reference_merged_vlm_unavailable",
    "auto_reference_concept_binding_ambiguous",
    "auto_reference_concept_unbound",
    "merged_reference_text_leak",
    "roster_over_budget",
]


@settings(max_examples=120, deadline=None)
@given(
    caps=st.lists(st.sampled_from(CAP_TOKENS), min_size=1, max_size=4),
    state=st.sampled_from(["completed", "completed_unverified", "needs_review", "not_completed"]),
    gate=st.booleans(),
)
def test_any_cap_reason_strictly_blocks_passed_deliverable_label(
    caps: list[str], state: str, gate: bool
) -> None:
    generation = generation_label_for(state, gate_passed=gate, cap_reasons=tuple(caps))
    edit = edit_label_for(
        state if state in {"completed", "completed_unverified"} else "completed",
        reason_code=None,
        defect_reasons=tuple(caps),
    )

    assert generation.label != LABEL_PASSED and edit.label != LABEL_PASSED
    assert set(caps) <= set(generation.reason_codes) | {"reason_codes_truncated"}


def test_a_clean_text_only_job_with_a_trusted_plan_and_no_caps_may_pass() -> None:
    # Example 6 shape: every concept dropped by intent adds no cap, so nothing blocks a pass.
    assert generation_label_for("completed", gate_passed=True).label == LABEL_PASSED
    assert generation_label_for("completed", gate_passed=False).label != LABEL_PASSED


def _catalogue_plan(
    text: str,
    concepts: tuple[RetrievedConcept, ...],
    gold: dict[str, str],
    *,
    prompt: str | None = None,
    plan: dict[str, Any] | None = None,
    leak_span: int = 24,
) -> MergedGenerationPlan:
    """Labelled contract fixture with an explicit catalogue; never raw-prompt retrieval."""
    from image_correction.merged_vlm_service import MergedStep

    service = service_for(
        TransportDouble(default=oracle(gold, prompt=prompt, plan=plan)),
        planning=fast_planning(),
        **FAST,
    )
    outcome = _run(
        service.run(
            MergedStep(
                mode="generate",
                job_id="catalogue-contract",
                original=natural(text),
                enhanced=None,
                source_image=None,
                concepts=concepts,
                target=TARGET,
                allow_cloud=False,
                escalation_job_id=None,
                edit_instruction=False,
            )
        )
    )
    return MergedGenerationPlan(
        outcome=outcome,
        concepts=concepts,
        descriptor=service.authoring_descriptor(outcome.call),
        leak_min_span_bytes=leak_span,
    )
