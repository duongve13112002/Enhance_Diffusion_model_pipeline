"""Prompt enhancement on an untrusted planner ledger behind the same-intent check (1071).

Fail-closed invariant under test: a rewrite made while the ledger is untrusted reaches a generator
only for a valid ledger of this prompt, under the profile's own state, written by the enhancer role
in this job, and on the bound ``same`` verdict for exactly the original and the sent rewrite.
Everything else is today's untrusted path. CPU doubles only; nothing here is live evidence.
"""

import asyncio
import copy
import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    GenerationEnhancementSettings,
    RuntimeSettings,
    runtime_settings_identity_payload,
)
from image_correction.generation_correction_skip import correction_limits
from image_correction.generation_jobs import GenerationJobState as State
from image_correction.generation_pipeline import (
    CAP_ENHANCED_ON_UNTRUSTED_LEDGER,
    GenerationPipelineService,
    GenerationSubmission,
    PromptOutcome,
    StageFailureError,
)
from image_correction.generation_prompt_budget import PromptBudgetError
from image_correction.prompt_enhancement import (
    REWRITE_STAGE,
    SAME_INTENT_STAGE,
    UNTRUSTED_LEDGER_REWRITE_ACCEPTED,
    untrusted_ledger_rewrite_accepted,
)
from image_correction.qwen_client import QwenClientError
from image_correction.reader_judges import ReaderIdentity
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.result_gate import FinalResultStatus
from image_correction.vast_flow_profile import merge_overlay
from scripts.r3_e2e import preflight_check as pf
from tests.support.model_text import reading_job
from tests.support.untrusted_ledger_rewrite import (
    CHECK,
    REWRITE,
    digest,
    harness,
    incomplete_ledger,
    job_document,
    judge_reply,
    outcome_document,
    plan_for,
    prepared,
    today_witnesses,
    untrusted_ledger,
)
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_batch_e1_pipeline import USER, finish
from tests.unit.test_generation_batch_e1_pipeline import image as request_image
from tests.unit.test_generation_enhancement import ROOT, enabled_payload, generation_settings
from tests.unit.test_generation_pipeline_failures import ACTOR, finished, submit, until
from tests.unit.test_generation_pipeline_runtime import PROMPT_TAGS, stages, tags_plan
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_generation_untrusted_keywords import (
    NOW,
    PHO,
    judge_replying,
    real_ledger_for,
    untrusted_stages,
)
from tests.unit.test_named_reference_verify_755 import load, r6e_document
from tests.unit.test_prompt_enhancement_modes import GeneratorTokenizerDouble, rewrite
from tests.unit.test_r3_e2e_preflight import config as preflight_config
from tests.unit.test_r3_e2e_preflight_fallback import write_plan

ON = {"untrusted_ledger": "same_intent_check"}
CAP = CAP_ENHANCED_ON_UNTRUSTED_LEDGER
PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/qwen-image-2-1.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)
# Digests of source 81e4df0b, taken before the first runtime edit of this change; the
# foreign-ledger one is of 3e6cd297, where that refusal is the code of 81e4df0b.
TODAY = {
    "enhancer_trusted_same_intent": (
        "4ddb8318bc0c2f15f51f6de4ea341c8a21e236ea9f5d8c875af41d535b9cefeb"
    ),
    "enhancer_trusted_ledger_check": (
        "bfad5fadbd18ed6c152e1fbd05c8b1c922f5c45128950adc93e7305ab95f0f58"
    ),
    "enhancer_untrusted": "ed6b71c9930820881be28528b3c62f12ef01a9926505866312458edce935b628",
    "enhancer_incomplete": "f7ec0f309e723c765c4f02a577719a3a72722cc2df80472f3175ef46cd443927",
    "enhancer_foreign": "b79963089d694c07ca9eb28bbbabdc298a4c427bae39006213e3469be83b4707",
    "job_untrusted_plain": "c26ea9aa440c120bdf9110ba78f224a9b454e5abb760460998ed2e056dcd3528",
    "job_trusted_plain": "e9bff3aa7421d1b8ae4ecd0e78bb91b0da900548a8107ae828fbfb5aac63377c",
    "job_untrusted_references": (
        "c1357b9ad77d6301812af4b2a4bb88cf230a793108b20fdbc4de36b914511394"
    ),
}


# --- nothing else changes ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_todays_value_keeps_every_record_byte_of_the_unedited_source(tmp_path):
    documents = await today_witnesses(tmp_path)
    assert {name: digest(value) for name, value in documents.items()} == TODAY
    assert documents["enhancer_trusted_same_intent"]["enhanced_prompt"] == REWRITE


@pytest.mark.asyncio
async def test_the_new_state_changes_nothing_for_a_trusted_invalid_or_foreign_ledger(tmp_path):
    documents = await today_witnesses(tmp_path, ON)
    for name in TODAY.keys() - {"enhancer_untrusted"}:
        assert digest(documents[name]) == TODAY[name], name
    assert digest(documents["enhancer_untrusted"]) != TODAY["enhancer_untrusted"]


# --- configuration -------------------------------------------------------------------------


@pytest.mark.parametrize("name", PROFILES)
def test_every_committed_profile_declares_todays_behaviour(name):
    block = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["generation_pipeline"][
        "enhancement"
    ]
    assert block["untrusted_ledger"] == "skip"
    del block["untrusted_ledger"]
    with pytest.raises(ValidationError, match="declare every setting"):
        GenerationEnhancementSettings.model_validate(block)


@pytest.mark.parametrize("overlay", ["vast-generation", "demo-8gb-generation-flow"])
def test_an_overlay_that_turns_the_rewrite_on_keeps_todays_behaviour(overlay):
    document = yaml.safe_load((ROOT / PROFILES[4]).read_text(encoding="utf-8"))
    path = ROOT / f"configs/overlays/{overlay}.yaml"
    merge_overlay(document, yaml.safe_load(path.read_text(encoding="utf-8")))
    block = document["generation_pipeline"]["enhancement"]
    assert (block["mode"], block["untrusted_ledger"]) == ("vlm", "skip")


@pytest.mark.parametrize("value", ["", "on", "off", "SKIP", True, False, None, 1])
def test_an_invalid_value_is_refused(value):
    with pytest.raises(ValidationError, match="untrusted_ledger"):
        generation_settings(untrusted_ledger=value)


@pytest.mark.parametrize("mode", ["off", "caller_supplied"])
def test_the_new_state_needs_a_mode_that_writes_a_rewrite(mode):
    with pytest.raises(ValidationError, match="same_intent_check needs a rewrite mode"):
        generation_settings(mode=mode, **ON)


def local_payload(**check):
    raw = enabled_payload(**ON)
    raw["vlm"]["enhancement"]["same_intent"] = CHECK | check
    raw["verification"]["attesting_providers"] = ["local"]
    return raw


def test_the_new_state_loads_with_the_check_and_moves_the_identity():
    settings = RuntimeSettings.model_validate(local_payload())
    assert settings.generation_pipeline.enhancement.untrusted_ledger == "same_intent_check"
    payload = runtime_settings_identity_payload(settings)
    assert payload["generation_pipeline"]["enhancement"]["untrusted_ledger"] == "same_intent_check"
    raw = local_payload()
    raw["generation_pipeline"]["enhancement"]["untrusted_ledger"] = "skip"
    today = runtime_settings_identity_payload(RuntimeSettings.model_validate(raw))
    assert "untrusted_ledger" not in today["generation_pipeline"]["enhancement"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"enabled": False}, r"untrusted_ledger same_intent_check needs .*same_intent enabled"),
        ({"max_calls_per_job": 0}, r"same_intent\.max_calls_per_job"),
        ({"max_calls_per_job": None}, r"same_intent\.max_calls_per_job"),
    ],
)
def test_the_new_state_without_a_check_or_a_call_budget_is_refused_by_name(change, message):
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(local_payload(**change))


def test_the_new_state_is_refused_beside_an_unlisted_judge_and_the_merged_route():
    raw = local_payload()
    raw["verification"]["attesting_providers"] = []
    with pytest.raises(ValidationError, match="attesting_providers"):
        RuntimeSettings.model_validate(raw)
    raw = local_payload()
    raw["merged_vlm"]["mode"] = "on"
    with pytest.raises(ValidationError, match="same_intent needs the direct enhancer route"):
        RuntimeSettings.model_validate(raw)


def test_the_haiku_round_composition_loads_with_the_new_state():
    document = r6e_document()
    document["generation_pipeline"]["enhancement"]["untrusted_ledger"] = "same_intent_check"
    settings = load(copy.deepcopy(document))
    assert settings.vlm.enhancement.provider_id == "claude"
    # Every rewrite, on any ledger, also needs the model-text reader: off refuses them all.
    reader = settings.requirement_planner.language_fields.model_text_reader
    assert (reader.mode, reader.provider_id, reader.max_calls) == ("judge", "claude", 1)
    assert settings.generation_pipeline.enhancement.untrusted_ledger == "same_intent_check"
    document["vlm"]["enhancement"]["same_intent"]["enabled"] = False
    with pytest.raises(ValidationError, match="same_intent"):
        load(document)


# --- the accepted rewrite and its record (A1) ----------------------------------------------


@pytest.mark.asyncio
async def test_an_accepted_rewrite_sees_the_references_and_records_what_did_not_run():
    script = harness(enhancement=ON)
    outcome = await prepared(script, untrusted_ledger(), references=2)
    assert outcome.enhanced_prompt == REWRITE
    assert outcome.generator_prompt.splitlines() == [
        REWRITE,
        "Image 1 shows the hat1.",
        "Image 2 shows the hat2.",
    ]
    assert outcome.send_references and outcome.enhancer_saw == (1, 2)
    rewrite_call, judge_call = script.calls
    assert (rewrite_call["stage"], judge_call["stage"]) == (REWRITE_STAGE, SAME_INTENT_STAGE)
    assert len(rewrite_call["images"]) == 2 and judge_call["images"] == ()
    shown = json.loads(judge_call["user_text"])
    assert (shown["original_prompt"], shown["rewritten_prompt"]) == (PROMPT_TAGS, REWRITE)
    lineage = outcome.lineage
    assert lineage["reason"] == UNTRUSTED_LEDGER_REWRITE_ACCEPTED
    assert lineage["untrusted_ledger"] == {
        "status": "complete",
        "coverage_verdict": "needs_review",
        "ledger_comparison": "not_applicable",
        "candidate_ledger": "not_applicable",
        "accepted_by": "same_intent",
    }
    assert lineage["ledger_check"] == "not_applicable"
    assert lineage["candidate_ledger_sha256"] is None
    assert lineage["verified"] is False and lineage["enhancement_status"] == "accepted"
    assert lineage["same_intent"]["verdict"] == "same"
    assert lineage["enhanced_prompt_sha256"] == hashlib.sha256(REWRITE.encode()).hexdigest()


@pytest.mark.asyncio
async def test_todays_value_never_calls_the_enhancer_on_an_untrusted_ledger():
    script = harness()
    outcome = await prepared(script, untrusted_ledger())
    assert script.calls == [] and outcome.enhanced_prompt is None
    assert outcome.lineage["reason"] == "original_ledger_untrusted"
    assert "untrusted_ledger" not in outcome.lineage


# --- which ledgers the state covers (A2) ---------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("enhancement", [{}, ON])
@pytest.mark.parametrize(
    ("ledger", "reason"),
    [
        (incomplete_ledger(), "original_ledger_invalid"),
        (real_ledger_for("hot beef pho", "hot beef pho"), "ledger_prompt_mismatch"),
        (None, "original_ledger_unavailable"),
    ],
)
async def test_an_invalid_foreign_or_missing_ledger_stays_refused(enhancement, ledger, reason):
    script = harness(enhancement=enhancement)
    result = await enhance(script, ledger)
    assert result.enhanced_prompt is None and result.lineage["reason"] == reason
    assert script.calls == [] and "untrusted_ledger" not in result.lineage


async def enhance(script, ledger, original=PROMPT_TAGS, **changes):
    with reading_job(original):
        return await script.enhancer.enhance(
            original,
            ledger=ledger,
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GeneratorTokenizerDouble.limit,
            request_id="test",
            generator_family="flux2",
            **changes,
        )


# --- every refusal of the check (A3, A5, A7, A9) and the index rule (A4) -------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("judge", "reason"),
    [
        (judge_reply("different"), "same_intent_different"),
        (judge_reply("uncertain"), "same_intent_uncertain"),
        (judge_reply("SAME"), "same_intent_reply_invalid"),
        (judge_reply(None), "same_intent_reply_invalid"),
        (judge_reply(content=""), "same_intent_reply_invalid"),
        (judge_reply(content='{"verdict": "same"}'), "same_intent_reply_invalid"),
        (judge_reply(binding="0" * 64), "same_intent_binding_mismatch"),
        (judge_reply(sha256="0" * 64), "same_intent_binding_mismatch"),
        (judge_reply(model="another-model"), "same_intent_identity_unverified"),
        (judge_reply(model=None), "same_intent_identity_unverified"),
        (RuntimeError("judge down"), "same_intent_call_failed"),
        (ValueError("judge broke"), "same_intent_call_failed"),
        (TimeoutError(), "same_intent_timeout"),
    ],
)
async def test_every_judge_failure_refuses_the_rewrite_by_name(judge, reason):
    script = harness(judge, enhancement=ON)
    outcome = await prepared(script, untrusted_ledger(), references=2)
    assert outcome.enhanced_prompt is None
    assert outcome.lineage["reason"] == reason
    assert outcome.lineage["untrusted_ledger"]["accepted_by"] is None
    assert outcome.lineage["verified"] is False
    assert not untrusted_ledger_rewrite_accepted(outcome.lineage)
    assert [call["stage"] for call in script.calls] == [REWRITE_STAGE, SAME_INTENT_STAGE]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("options", "reason", "calls"),
    [
        ({"same_intent": None}, "same_intent_unavailable", 0),
        ({"attesting": ()}, "same_intent_provider_unlisted", 1),
        ({"candidate": PROMPT_TAGS}, "untrusted_ledger_rewrite_unchanged", 1),
        ({"candidate": f"{REWRITE}, as in image 1"}, "candidate_contains_image_index", 1),
        ({"candidate": f"{REWRITE}, as in image 7"}, "candidate_image_index_unbound", 1),
    ],
)
async def test_a_rewrite_no_judge_accepted_is_refused_by_name(options, reason, calls):
    script = harness(enhancement=ON, **options)
    outcome = await prepared(script, untrusted_ledger(), references=2)
    assert outcome.enhanced_prompt is None and outcome.lineage["reason"] == reason
    assert len(script.calls) == calls
    assert SAME_INTENT_STAGE not in [call["stage"] for call in script.calls]


@pytest.mark.asyncio
async def test_a_spent_judge_budget_refuses_without_a_call():
    script = harness(enhancement=ON)
    lineage = {"verification_calls": CHECK["max_calls_per_job"]}
    reason = await script.enhancer._check_same_intent(
        SimpleNamespace(), PROMPT_TAGS, REWRITE, "test", 1e12, lineage
    )
    assert reason == "same_intent_budget_exhausted"
    assert lineage == {"verification_calls": CHECK["max_calls_per_job"]}


@pytest.mark.asyncio
async def test_a_teardown_error_after_the_verdict_keeps_nothing_accepted():
    script = harness(enhancement=ON, exit_error=RuntimeError("test-only teardown failure"))
    outcome = await prepared(script, untrusted_ledger())
    assert outcome.enhanced_prompt is None and outcome.lineage["reason"] == "enhancer_failed"
    assert outcome.lineage["untrusted_ledger"]["accepted_by"] is None


# --- a judge call that raises names the judge ------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "reason", "detail", "cap"),
    [
        (RuntimeError("down"), "same_intent_call_failed", "enhancer_failed", "unavailable"),
        (ValueError("broke"), "same_intent_call_failed", "invalid_output", "unavailable"),
        (
            QwenClientError("service_unavailable", "test-only"),
            "same_intent_call_failed",
            "refused_service_unavailable",
            "unavailable",
        ),
        (
            QwenClientError("deadline_exceeded", "test-only"),
            "same_intent_timeout",
            "refused_deadline_exceeded",
            "timeout",
        ),
    ],
)
async def test_a_judge_outage_is_named_and_keeps_the_routes_own_code(error, reason, detail, cap):
    outcome = await prepared(harness(error, enhancement=ON), untrusted_ledger())
    lineage = outcome.lineage
    assert outcome.enhanced_prompt is None and outcome.cap_reasons == (f"enhancement_{cap}",)
    assert (lineage["reason"], lineage["reason_detail"]) == (reason, detail)
    assert "judge_call_raised" not in lineage and lineage["enhancement_status"] == "fallback"


@pytest.mark.asyncio
async def test_only_a_judge_failure_on_an_untrusted_ledger_is_renamed():
    # The rewrite call itself failed: no judge ran.
    script = harness(enhancement=ON)
    script.script[REWRITE_STAGE] = [RuntimeError("test-only rewrite outage")]
    outcome = await prepared(script, untrusted_ledger())
    assert outcome.lineage["reason"] == "enhancer_failed"
    # A trusted ledger keeps the reason of every stored record.
    trusted = await prepared(harness(RuntimeError("down"), enhancement=ON), tags_plan().ledger)
    assert trusted.lineage["reason"] == "enhancer_failed"
    for lineage in (outcome.lineage, trusted.lineage):
        assert "reason_detail" not in lineage and "judge_call_raised" not in lineage


@pytest.mark.asyncio
async def test_the_claude_route_names_a_judge_outage_too(monkeypatch):
    """The real Claude attempt over a labelled client double; no provider call."""

    from image_correction import claude_escalation

    class ClientDouble:
        image_transfers = ()

        def __init__(self, *_args, **_kwargs):
            pass

        def admission_refusal(self):
            return None

        async def request_inline_completion(self, **kwargs):
            if kwargs["stage"] == SAME_INTENT_STAGE:
                raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
            content = rewrite(REWRITE)
            return SimpleNamespace(content=content, sha256=digest(content), model_identity="haiku")

    monkeypatch.setattr(claude_escalation, "ClaudePrimaryRewriteClient", ClientDouble)
    script = harness(enhancement=ON)
    script.enhancer._claude_primary = SimpleNamespace(
        controller=SimpleNamespace(model_id="haiku", runtime_revision="test"),
        manifest=None,
        allow_cloud=True,
    )
    with reading_job(PROMPT_TAGS, allow_cloud=True):
        result = await script.enhancer.enhance(
            PROMPT_TAGS,
            ledger=untrusted_ledger(),
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GeneratorTokenizerDouble.limit,
            request_id="fixture-job",
            generator_family="flux2",
            allow_cloud=True,
        )
    assert result.enhanced_prompt is None and script.calls == []
    assert result.lineage["reason"] == "same_intent_call_failed"
    assert result.lineage["reason_detail"] == "claude_provider_failure"


# --- routes the state does not widen (A8) --------------------------------------------------


@pytest.mark.asyncio
async def test_a_caller_prompt_and_a_merged_candidate_keep_todays_refusal():
    caller = harness(enhancement=ON | {"mode": "caller_or_vlm", "verify_caller_supplied": True})
    result = await enhance(caller, untrusted_ledger(), supplied=REWRITE)
    merged = harness(enhancement=ON)
    other = await enhance(
        merged,
        untrusted_ledger(),
        merged_candidate=REWRITE,
        merged_image_references=(),
        merged_writer_identity=ReaderIdentity("local", "qwen35-2b"),
    )
    for script, outcome in ((caller, result), (merged, other)):
        assert outcome.enhanced_prompt is None and script.calls == []
        assert outcome.lineage["reason"] == "original_ledger_untrusted"
        assert "untrusted_ledger" not in outcome.lineage


# --- the stored verdict is recomputed (A1, A6) ---------------------------------------------


@pytest.mark.asyncio
async def test_only_the_untouched_record_under_the_same_profile_verifies_again():
    script = harness(enhancement=ON)
    outcome = await prepared(script, untrusted_ledger())
    lineage = outcome.lineage

    def verifies(record=lineage, enhancer=script.enhancer, **changes):
        fields = {"candidate": REWRITE, "original": PROMPT_TAGS} | changes
        return enhancer.verify_model_text_reading(
            lineage=record,
            roster=(),
            request_sha256=hashlib.sha256(PROMPT_TAGS.encode()).hexdigest(),
            allow_cloud=False,
            merged_writer=None,
            **fields,
        )

    assert verifies()
    assert not verifies(candidate=REWRITE + ".")
    assert not verifies(original="a dog")
    assert not verifies(original=None)
    assert not verifies(enhancer=harness().enhancer)
    assert not verifies(enhancer=harness(enhancement=ON, same_intent=None).enhancer)
    row = lineage["untrusted_ledger"]
    for change in (
        # Relabelled as a ledger-checked rewrite, or with its own mark removed.
        {"reason": "same_intent_verified"},
        {"reason": "ledger_additive_verified", "verified": True},
        {"verified": True},
        {"ledger_check": "additive"},
        {"origin": "merged_vlm"},
        {"untrusted_ledger": row | {"accepted_by": None}},
        {"untrusted_ledger": row | {"ledger_comparison": "passed"}},
        {"untrusted_ledger": row | {"candidate_ledger": "passed"}},
        {"untrusted_ledger": None},
        {"same_intent": lineage["same_intent"] | {"verdict": "different"}},
        {"same_intent": lineage["same_intent"] | {"response_json": "{}"}},
        {"same_intent": None},
    ):
        assert not verifies(lineage | change), change


ACCEPTED = {
    "reason": UNTRUSTED_LEDGER_REWRITE_ACCEPTED,
    "origin": "vlm",
    "verified": False,
    "ledger_check": "not_applicable",
    "candidate_ledger_sha256": None,
    "untrusted_ledger": {
        "ledger_comparison": "not_applicable",
        "candidate_ledger": "not_applicable",
        "accepted_by": "same_intent",
    },
    "same_intent": {"verdict": "same"},
}


@given(
    key=st.sampled_from(sorted(ACCEPTED)),
    value=st.none() | st.booleans() | st.text(max_size=12) | st.integers() | st.just({}),
)
def test_any_other_value_in_the_statement_is_not_an_acceptance(key, value):
    assert untrusted_ledger_rewrite_accepted(ACCEPTED)
    changed = ACCEPTED | {key: value}
    # Type-exact: 0 is not the recorded ``false``.
    same = type(value) is type(ACCEPTED[key]) and value == ACCEPTED[key]
    assert untrusted_ledger_rewrite_accepted(changed) is same


# --- whole jobs through the real enhancer --------------------------------------------------


def on_settings(base=None, *, mode="vlm", value="same_intent_check", **deadlines):
    settings = base or pipeline_settings()
    return settings.model_copy(
        update={
            "enhancement": settings.enhancement.model_copy(
                update={"mode": mode, "untrusted_ledger": value}
            ),
            "deadlines": settings.deadlines.model_copy(update=deadlines),
        }
    )


def real_enhancement(scripted, script):
    """Route the scripted stages' prompt step and its re-check through the real runtime."""

    built = stages(enhancer=script.enhancer)[0]

    async def prepare(context, plan, references, images):
        scripted._log("prepare_prompt", context)
        return await built.prepare_prompt(context, plan, references, images)

    scripted.prepare_prompt = prepare
    scripted.validate_prompt_reading = built.validate_prompt_reading
    return scripted


async def run_job(tmp_path, script, settings, *, ledger=None, **fields):
    scripted = real_enhancement(ScriptedStages(settings), script)
    scripted.plan_override = plan_for(ledger or untrusted_ledger())
    service = make_service(tmp_path, scripted, settings=settings)[0]
    job = await finished(service, prompt=PROMPT_TAGS, n=1, seed=7, **fields)
    await service.aclose()
    return job, scripted


async def run_reference_job(tmp_path, script, value="same_intent_check"):
    prompt = "hot beef pho"
    settings, scripted, _, _ = untrusted_stages(
        prompt, judge=judge_replying("affirmed"), ledger=real_ledger_for(prompt, prompt)
    )
    settings = on_settings(settings, value=value)
    real_enhancement(scripted, script)
    service = make_service(tmp_path, scripted, settings=settings, clock=lambda: NOW)[0]
    job = await finished(service, prompt=prompt, n=1, seed=7)
    await service.aclose()
    return job, scripted


@pytest.mark.asyncio
async def test_an_accepted_job_sends_the_rewrite_and_carries_its_own_cap(tmp_path):
    job, scripted = await run_job(tmp_path, harness(enhancement=ON), on_settings())
    assert scripted.calls["generate_args"][0][1] == REWRITE
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["caps"] == [CAP, "ledger_untrusted"]
    assert untrusted_ledger_rewrite_accepted(job.record["prompt"]["lineage"])
    assert "untrusted_prompt" not in scripted.names()
    # The verifier judges the job against its own caps, never as a pass.
    assert set(scripted.calls["accept_args"][0]["caps"]) == {CAP, "ledger_untrusted"}


@pytest.mark.asyncio
async def test_an_accepted_job_sends_its_retrieved_references_with_the_rewrite(tmp_path):
    script = harness(enhancement=ON)
    job, scripted = await run_reference_job(tmp_path, script)
    _call, prompt, sent = scripted.calls["generate_args"][0]
    assert prompt.startswith(f"{REWRITE}\nImage 1 shows") and len(sent) == 1
    assert len(script.calls[0]["images"]) == 1
    assert {CAP, "ledger_untrusted"} <= set(job.record["caps"])
    assert job.state is State.COMPLETED_UNVERIFIED


@pytest.mark.asyncio
async def test_a_refused_rewrite_sends_exactly_todays_prompt(tmp_path):
    today, plain = await run_job(tmp_path / "t", harness(), on_settings(value="skip"))
    script = harness(judge_reply("different"), enhancement=ON)
    job, scripted = await run_job(tmp_path / "n", script, on_settings())
    before, after = job_document(today, plain), job_document(job, scripted)
    for key in ("state", "generator_prompt", "sent", "call", "accepted_references"):
        assert after[key] == before[key], key
    for key in ("generator_prompt_sha256", "enhanced_prompt_sha256", "send_references"):
        assert after["prompt"][key] == before["prompt"][key], key
    assert after["caps"] == ["enhancement_unavailable", "ledger_untrusted"]
    lineage = after["prompt"]["lineage"]
    assert lineage["reason"] == "same_intent_different" and "skipped" not in lineage
    assert (lineage["mode"], lineage["path"]) == ("vlm", "untrusted_ledger_fallback")
    assert "roster" not in lineage and "prompt_budget" not in lineage
    assert before["prompt"]["lineage"] == {"skipped": "ledger_untrusted"}


@pytest.mark.asyncio
async def test_a_refused_rewrite_keeps_todays_roster_and_references(tmp_path):
    today, plain = await run_reference_job(tmp_path / "t", harness(), "skip")
    script = harness(judge_reply("uncertain"), enhancement=ON)
    job, scripted = await run_reference_job(tmp_path / "n", script)
    assert plain.calls["generate_args"][0][1:] == scripted.calls["generate_args"][0][1:]
    assert scripted.names().count("untrusted_prompt") == 1
    assert set(job.record["caps"]) - set(today.record["caps"]) == {"enhancement_unavailable"}
    assert job.record["prompt"]["lineage"]["reason"] == "same_intent_uncertain"


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["prompt_too_long", "prompt_tokenizer_setup_required"])
async def test_a_failure_of_the_stage_itself_keeps_todays_job(tmp_path, code):
    """The token check of the enhancement stage fails: the plain path still serves the job."""

    settings = on_settings()
    scripted = ScriptedStages(settings)
    built = stages(enhancer=harness(judge_reply("different"), enhancement=ON).enhancer)[0]
    real_factory = built._prompt_budget_factory

    def refuse(*_args):
        raise PromptBudgetError(code, "test-only refusal")

    def too_long(generator_id):
        budget = real_factory(generator_id)
        budget.check = refuse
        return budget

    built._prompt_budget_factory = too_long if code == "prompt_too_long" else refuse
    scripted.prepare_prompt = built.prepare_prompt
    scripted.plan_override = plan_for(untrusted_ledger())
    service = make_service(tmp_path, scripted, settings=settings)[0]
    job = await finished(service, prompt=PROMPT_TAGS, n=1)
    await service.aclose()
    assert job.state is State.COMPLETED_UNVERIFIED
    assert scripted.calls["generate_args"][0][1] == PROMPT_TAGS
    assert job.record["caps"] == ["enhancement_unavailable", "ledger_untrusted"]
    lineage = job.record["prompt"]["lineage"]
    assert lineage["reason"] == code and lineage["untrusted_ledger"]["accepted_by"] is None


@pytest.mark.asyncio
async def test_a_stage_overrun_keeps_todays_prompt_and_the_timeout_cap(tmp_path):
    script = harness((30, judge_reply()), enhancement=ON)
    job, scripted = await run_job(tmp_path, script, on_settings(enhancement_seconds=1))
    assert scripted.calls["generate_args"][0][1] == PROMPT_TAGS
    assert job.record["caps"] == ["enhancement_timeout", "ledger_untrusted"]
    lineage = job.record["prompt"]["lineage"]
    assert (lineage["reason"], lineage["stage_overrun"]) == ("timeout", "enhancement_timeout")
    assert lineage["untrusted_ledger"]["accepted_by"] is None
    assert script.closed == script.entered == 1


@pytest.mark.asyncio
async def test_a_cancel_during_the_check_stays_a_cancel(tmp_path):
    script = harness((30, judge_reply()), enhancement=ON)
    settings = on_settings()
    scripted = real_enhancement(ScriptedStages(settings), script)
    scripted.plan_override = plan_for(untrusted_ledger())
    service = make_service(tmp_path, scripted, settings=settings)[0]
    job = await submit(service, prompt=PROMPT_TAGS, n=1)
    await until(lambda: len(script.calls) == 2)
    ended = await asyncio.wait_for(service.cancel(ACTOR, job.job_id), timeout=20)
    await service.wait_idle()
    assert ended.state is State.CANCELLED
    assert "generate_call" not in scripted.names() and script.closed == 1
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["skip", "caller_prompt", "mode_off", "invalid_ledger", "merged_plan"]
)
async def test_the_stage_is_not_entered_outside_the_allowlist(tmp_path, case):
    script = harness(enhancement=ON)
    settings = on_settings(
        value="skip" if case == "skip" else "same_intent_check",
        mode={"mode_off": "off", "caller_prompt": "caller_or_vlm"}.get(case, "vlm"),
    )
    ledger = incomplete_ledger() if case == "invalid_ledger" else untrusted_ledger()
    if case == "merged_plan":
        service = object.__new__(GenerationPipelineService)
        service._settings = settings
        run = SimpleNamespace(submission=SimpleNamespace(prompt=PROMPT_TAGS, enhanced_prompt=None))
        assert service._may_rewrite_untrusted(run, plan_for(ledger))
        merged = replace(plan_for(ledger), merged=SimpleNamespace())
        assert not service._may_rewrite_untrusted(run, merged)
        return
    fields = {"enhanced_prompt": REWRITE} if case == "caller_prompt" else {}
    job, scripted = await run_job(tmp_path, script, settings, ledger=ledger, **fields)
    assert script.calls == [] and "prepare_prompt" not in scripted.names()
    assert scripted.calls["generate_args"][0][1] == PROMPT_TAGS
    assert job.record["prompt"]["lineage"] == {"skipped": "ledger_untrusted"}
    assert job.record["caps"] == ["ledger_untrusted"]


@pytest.mark.asyncio
async def test_a_stage_that_claims_another_acceptance_is_dropped(tmp_path):
    """A stage double returns a rewrite with a trusted-ledger reason: it never reaches FLUX."""

    settings = on_settings()
    scripted = ScriptedStages(settings)
    scripted.plan_override = plan_for(untrusted_ledger())
    scripted.prompt_override = PromptOutcome(
        generator_prompt=REWRITE,
        enhanced_prompt=REWRITE,
        send_references=False,
        cap_reasons=(),
        enhancer_saw=(),
        lineage=ACCEPTED | {"reason": "same_intent_verified"},
    )
    service = make_service(tmp_path, scripted, settings=settings)[0]
    job = await finished(service, prompt=PROMPT_TAGS, n=1)
    await service.aclose()
    assert scripted.calls["generate_args"][0][1] == PROMPT_TAGS
    assert job.record["caps"] == ["enhancement_unavailable", "ledger_untrusted"]
    assert job.record["prompt"]["enhanced_prompt_sha256"] is None
    assert job.record["prompt"]["lineage"]["reason"] == "enhanced_prompt_trust_unbound"


# --- a rewrite never costs the job its references (review F1) --------------------------------


async def roster_job(tmp_path, script, value="same_intent_check", *, user=False, change=None):
    """One retrieved-reference job with the real composition on both prompt paths."""

    settings, scripted, _, _ = untrusted_stages(
        PHO, judge=judge_replying("affirmed"), ledger=real_ledger_for(PHO, PHO)
    )
    texts = settings.prompt_text_record.model_copy(update={"enabled": True})
    settings = on_settings(settings, value=value).model_copy(update={"prompt_text_record": texts})
    scripted.reference_family = "qwen_image"
    built = stages(enhancer=script.enhancer)[0]
    for name in ("prepare_prompt", "untrusted_prompt", "validate_prompt_reading"):
        setattr(scripted, name, getattr(built, name))
    if change is not None:
        scripted.untrusted_prompt = change
    service = make_service(tmp_path, scripted, settings=settings, clock=lambda: NOW)[0]
    fields = {"user_references": (request_image(USER, "mine"),)} if user else {}
    submission = GenerationSubmission(PHO, n=1, seed=7, **fields)
    job = await finish(service, submission, (USER,) if user else ())
    await service.aclose()
    return job, [call[1:] for call in scripted.calls.get("generate_args", [])]


def words(count):
    return harness(candidate=" ".join(["soup"] * count), enhancement=ON)


def preflight(job, directory, **changes):
    write_plan(directory, PHO)
    return pf.check_prompt({"record": job.record}, preflight_config(**changes), directory)


@pytest.mark.asyncio
@pytest.mark.parametrize("user", [False, True])
async def test_a_rewrite_too_long_for_the_references_sends_todays_prompt(tmp_path, user):
    today, plain = await roster_job(tmp_path / "t", harness(), "skip", user=user)
    job, sent = await roster_job(tmp_path / "n", words(510), user=user)
    assert sent == plain and len(sent[0][1]) == (2 if user else 1)
    assert (job.state, job.reason_code) == (today.state, today.reason_code)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert set(job.record["caps"]) - set(today.record["caps"]) == {"enhancement_unavailable"}
    assert "roster_over_budget" not in job.record["caps"] and CAP not in job.record["caps"]
    prompt = job.record["prompt"]
    lineage = prompt["lineage"]
    assert prompt["enhanced_prompt_sha256"] is None and "enhanced_prompt_text" not in prompt
    assert prompt["send_references"] is True
    assert (lineage["reason"], lineage["enhancement_status"]) == ("roster_over_budget", "fallback")
    assert lineage["path"] == "untrusted_ledger_fallback"
    # The judge's verdict stays as evidence; nothing still states an accepted rewrite.
    assert lineage["same_intent"]["verdict"] == "same"
    assert lineage["untrusted_ledger"]["accepted_by"] is None and lineage["verified"] is False
    assert not untrusted_ledger_rewrite_accepted(lineage)
    assert lineage["enhanced_prompt_sha256"] is None
    assert not {"model_text_reading", "roster_over_budget"} & set(lineage)
    if not user:
        # The record is one a round can admit by listing the reason.
        checked = preflight(job, tmp_path, allowed_fallback_reasons=["roster_over_budget"])
        assert checked["outcome"] == "prompt_fallback_composed"


@pytest.mark.asyncio
async def test_the_rewrite_is_kept_up_to_the_exact_limit(tmp_path):
    _, plain = await roster_job(tmp_path / "t", harness(), "skip")
    # The FLUX.2 klein prompt limit of the test profile, counted by the word tokenizer double.
    limit = pipeline_settings().generators[GENERATOR].client.request.max_prompt_tokens
    roster = len(plain[0][0].split()) - len(PHO.split())
    job, sent = await roster_job(tmp_path / "at", words(limit - roster))
    assert len(sent[0][0].split()) == limit and sent[0][0].startswith("soup soup")
    assert len(sent[0][1]) == 1 and CAP in job.record["caps"]
    # The same record passes the run preflight: rewrite plus recorded roster is what was sent.
    assert preflight(job, tmp_path)["outcome"] == "prompt_rewrite_composed"
    job, sent = await roster_job(tmp_path / "over", words(limit - roster + 1))
    assert sent == plain and job.record["prompt"]["lineage"]["reason"] == "roster_over_budget"


@pytest.mark.asyncio
@pytest.mark.parametrize("todays", ["drops_the_references", "cannot_be_sent"])
async def test_the_rewrite_stays_when_todays_prompt_sends_no_reference_either(tmp_path, todays):
    async def untrusted_prompt(_context, _plan, _references, _images):
        if todays == "cannot_be_sent":
            raise StageFailureError("prompt_too_long")
        return PromptOutcome(PHO, None, False, ("roster_over_budget",), (), {})

    job, sent = await roster_job(tmp_path, words(510), change=untrusted_prompt)
    assert sent == [(" ".join(["soup"] * 510), ())]
    assert job.state is State.COMPLETED_UNVERIFIED
    assert {CAP, "roster_over_budget"} <= set(job.record["caps"])
    assert untrusted_ledger_rewrite_accepted(job.record["prompt"]["lineage"])


# --- resume and the trust pairing (A6) -----------------------------------------------------


@pytest.mark.asyncio
async def test_a_resumed_job_reuses_the_checked_rewrite_and_its_cap(tmp_path):
    script = harness(enhancement=ON)
    settings = on_settings()
    first = real_enhancement(ScriptedStages(settings), script)
    first.plan_override = plan_for(untrusted_ledger())
    crashed = await crash(
        tmp_path,
        at="generate1",
        n=1,
        settings=settings,
        stages=first,
        submission=GenerationSubmission(prompt=PROMPT_TAGS, n=1),
    )
    second = real_enhancement(ScriptedStages(settings), script)
    service, second, _ = await restart(crashed, tmp_path, stages=second)
    job = job_of(crashed)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record.get("failure")
    assert "prepare_prompt" not in second.names() and len(script.calls) == 2
    assert second.calls["generate_args"][0][1] == REWRITE
    assert {CAP, "ledger_untrusted"} <= set(job.record["caps"])
    await service.aclose()


@pytest.mark.parametrize(
    ("trusted", "value", "lineage", "caps", "expected"),
    [
        (False, "same_intent_check", ACCEPTED, (CAP,), True),
        (False, "same_intent_check", ACCEPTED, (), False),
        (False, "skip", ACCEPTED, (CAP,), False),
        (False, "same_intent_check", {"reason": "same_intent_verified"}, (CAP,), False),
        (True, "same_intent_check", ACCEPTED, (CAP,), False),
        (True, "same_intent_check", ACCEPTED, (), False),
        (True, "skip", {"reason": "same_intent_verified"}, (CAP,), False),
        (True, "skip", {"reason": "same_intent_verified"}, (), True),
        (True, "same_intent_check", {"reason": "ledger_additive_verified"}, (), True),
    ],
)
def test_a_rewrite_must_have_been_accepted_for_the_jobs_own_ledger_trust(
    trusted, value, lineage, caps, expected
):
    service = object.__new__(GenerationPipelineService)
    service._settings = on_settings(value=value)
    prompt = PromptOutcome(REWRITE, REWRITE, False, caps, (), lineage)
    assert service._rewrite_matches_trust(prompt, trusted) is expected


@pytest.mark.asyncio
async def test_a_stored_untrusted_rewrite_on_a_trusted_job_stops_for_review(tmp_path):
    settings = on_settings()
    scripted = ScriptedStages(settings)
    scripted.plan_override = tags_plan()
    scripted.prompt_override = PromptOutcome(REWRITE, REWRITE, False, (CAP,), (), ACCEPTED)
    service = make_service(tmp_path, scripted, settings=settings)[0]
    job = await finished(service, prompt=PROMPT_TAGS, n=1)
    await service.aclose()
    assert job.state is State.NEEDS_REVIEW
    assert job.reason_code == "enhanced_prompt_trust_unbound"
    assert "generate_call" not in scripted.names()


# --- a consumer of the cap -----------------------------------------------------------------


def test_the_cap_is_a_limit_no_correction_can_lift():
    caps = {"ledger_untrusted", CAP}
    reasons = {f"capped_{cap}" for cap in caps}
    assert correction_limits(FinalResultStatus.COMPLETED_UNVERIFIED, caps, reasons) == (
        CAP,
        "ledger_untrusted",
    )


def test_the_accepted_document_is_plain_json():
    outcome = PromptOutcome(REWRITE, REWRITE, False, (CAP,), (), ACCEPTED)
    document = outcome_document(outcome)
    assert json.loads(json.dumps(document)) == document
