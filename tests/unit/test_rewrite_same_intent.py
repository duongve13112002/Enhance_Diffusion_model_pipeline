"""Decisions 787 and 790 exercised with labelled CPU transport and reader doubles."""

import hashlib
import json
from types import SimpleNamespace

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.generation_pipeline import StageReviewError
from image_correction.model_text_reader import ModelTextReadingError, current_model_text_session
from image_correction.prompt_enhancement import REWRITE_STAGE, SAME_INTENT_STAGE
from image_correction.vlm_selection import SameIntentSettings
from tests.unit.test_generation_pipeline_runtime import (
    PROMPT_TAGS,
    GenerationCall,
    context,
    pipeline_settings,
    stages,
    tags_plan,
)
from tests.unit.test_model_text_reader import job, reader
from tests.unit.test_named_reference_verify_755 import load, r6e_document
from tests.unit.test_prompt_enhancement_modes import Harness, rewrite

CHECK = {
    "enabled": True,
    "max_calls_per_job": 2,
    "timeout_seconds": 4.25,
    "max_output_tokens": 173,
}
CANDIDATE = "Two red cups and no plates. Hai cốc đỏ."


@pytest.mark.asyncio
@given(
    verdict=st.sampled_from(["same", "different", "uncertain", "SAME", True, None]),
    binding_ok=st.booleans(),
    model_ok=st.booleans(),
    digest_ok=st.booleans(),
    attesting=st.booleans(),
    extra=st.sampled_from(["", ', "extra": false', ', "verdict": "same"']),
)
@example(verdict="same", binding_ok=True, model_ok=True, digest_ok=True, attesting=True, extra="")
@example(verdict="same", binding_ok=False, model_ok=True, digest_ok=True, attesting=True, extra="")
@example(
    verdict="different", binding_ok=True, model_ok=True, digest_ok=True, attesting=True, extra=""
)
@example(verdict="same", binding_ok=True, model_ok=True, digest_ok=True, attesting=False, extra="")
async def test_changed_rewrite_requires_a_bound_attesting_pass(
    verdict, binding_ok, model_ok, digest_ok, attesting, extra
):
    def reply(kwargs):
        request = json.loads(kwargs["user_text"])
        assert request["rewritten_prompt"] == CANDIDATE
        assert kwargs["images"] == ()
        assert kwargs["timeout_seconds"] == CHECK["timeout_seconds"]
        assert kwargs["max_output_tokens"] == CHECK["max_output_tokens"]
        binding = request["request_sha256"] if binding_ok else "bad binding"
        payload = json.dumps({"request_sha256": binding, "verdict": verdict})
        content = payload[:-1] + extra + "}"
        return SimpleNamespace(
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest() if digest_ok else "bad digest",
            model_identity="qwen35-2b" if model_ok else "bad-model",
        )

    harness = Harness(
        {REWRITE_STAGE: [rewrite(CANDIDATE)], SAME_INTENT_STAGE: [reply]},
        same_intent=CHECK,
        attesting_providers=("local",) if attesting else (),
    )
    result = await harness.run()
    passes = verdict == "same" and binding_ok and model_ok and digest_ok and attesting and not extra
    assert result.enhanced_prompt == (CANDIDATE if passes else None)
    assert result.lineage["verified"] is passes
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE] + (
        [SAME_INTENT_STAGE] if attesting else []
    )
    if attesting:
        assert result.lineage["verification_call_budget"] == CHECK["max_calls_per_job"]
    if passes:
        assert harness.enhancer._verify_same_intent(
            harness.calls[0]["user_text"], CANDIDATE, "qwen35-2b", result.lineage
        )
        assert not harness.enhancer._verify_same_intent(
            harness.calls[0]["user_text"], CANDIDATE + " ", "qwen35-2b", result.lineage
        )


@pytest.mark.parametrize("key", list(CHECK))
def test_same_intent_profile_requires_every_value(key):
    raw = dict(CHECK)
    del raw[key]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        SameIntentSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("enabled", "true"),
        ("max_calls_per_job", 0),
        ("timeout_seconds", float("inf")),
        ("max_output_tokens", 0),
    ],
)
def test_same_intent_profile_rejects_invalid_values(key, value):
    with pytest.raises(ValidationError, match=key):
        SameIntentSettings.model_validate(CHECK | {key: value})


def test_named_route_requires_the_switch_and_budget_for_followups():
    raw = r6e_document()
    block = raw["vlm"]["enhancement"]["same_intent"]
    block["enabled"] = False
    with pytest.raises(ValidationError, match="same_intent"):
        load(raw)
    block["enabled"] = True
    block["max_calls_per_job"] = 2
    raw["claude"]["escalation"]["budget"]["max_calls_per_job"] = 4
    with pytest.raises(ValidationError, match="window capacity"):
        load(raw)
    raw["claude"]["escalation"]["budget"]["max_calls_per_job"] = 5
    assert load(raw).vlm.enhancement.same_intent.max_calls_per_job == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("exit_error", [None, RuntimeError("test-only teardown failure")])
async def test_failed_candidate_reader_keeps_first_reason_and_generation_uses_original(exit_error):
    def broken_reader(**_kwargs):
        raise RuntimeError("test-only candidate read failure")

    profile = pipeline_settings()
    harness = Harness(
        {REWRITE_STAGE: [rewrite(CANDIDATE)]},
        generation=profile.enhancement.model_copy(update={"mode": "vlm"}),
        exit_error=exit_error,
    )
    harness.enhancer._model_text_reader = reader(broken_reader, max_calls=1)
    built, generator, _ = stages(enhancer=harness.enhancer)
    request = context()
    with job() as parent:
        prepared = await built.prepare_prompt(request, tags_plan(), (), {})
        assert prepared.enhanced_prompt is None
        assert prepared.lineage["reason"] == "model_text_reader_failed"
        assert prepared.lineage["reason_detail"] == "RuntimeError"
        assert current_model_text_session() is parent and parent.spent == 1
        await built.generate_call(
            request, GenerationCall(seed=1, n=1), prepared.generator_prompt, ()
        )
        assert generator.calls[0][0] == PROMPT_TAGS

        # Image or reference readers still fail the shared job closed.
        parent.invalidate("model_text_reader_failed", "ValueError")
        with pytest.raises(ModelTextReadingError, match="model_text_reader_failed"):
            current_model_text_session()
        with pytest.raises(StageReviewError, match="model_text_reader_failed"):
            await built.generate_call(request, GenerationCall(seed=2, n=1), PROMPT_TAGS, ())
        assert len(generator.calls) == 1
