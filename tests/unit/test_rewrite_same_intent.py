"""Decisions 787 and 790 exercised with labelled CPU transport and reader doubles."""

import hashlib
import json
from types import SimpleNamespace

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import PROMPT_TEXT_TOO_LARGE, GenerationPromptTextRecordSettings
from image_correction.generation_pipeline import StageReviewError
from image_correction.model_text_reader import ModelTextReadingError, current_model_text_session
from image_correction.prompt_enhancement import (
    REWRITE_STAGE,
    SAME_INTENT_STAGE,
    same_intent_request,
    same_intent_user_text,
)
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
    "max_reason_characters": 24,
    "max_rejected_candidate_characters": 16,
}
# The two record bounds are optional while the check is off, so they are not "every setting".
RECORD_BOUNDS = ("max_reason_characters", "max_rejected_candidate_characters")


def text_record(enabled: bool, max_bytes: int) -> GenerationPromptTextRecordSettings:
    return GenerationPromptTextRecordSettings.model_validate(
        {"enabled": enabled, "max_bytes": max_bytes}
    )


REASON = "The rewrite adds a second plate, which changes the count of dishes."
CANDIDATE = "Two red cups and no plates. Hai cốc đỏ."
# A record byte cap far above the candidate, so only the opt-in decides whether text is stored.
ROOMY = 4 * len(CANDIDATE.encode("utf-8"))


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
        assert request["max_reason_characters"] == CHECK["max_reason_characters"]
        binding = request["request_sha256"] if binding_ok else "bad binding"
        payload = json.dumps({"request_sha256": binding, "verdict": verdict, "reason": REASON})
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
        prompt_text_record=text_record(True, ROOMY),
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
    judged = (
        verdict in {"same", "different", "uncertain"}
        and binding_ok
        and model_ok
        and digest_ok
        and attesting
        and not extra
    )
    record = result.lineage.get("same_intent")
    assert (record is not None) == judged
    if record is not None:
        # The judge's reason is kept cut to the profile bound, whatever the verdict.
        assert record["reason"] == REASON[: CHECK["max_reason_characters"]]
        assert record["reason_truncated"] is True
        if verdict == "same":
            assert "rejected_candidate" not in record
        else:
            # The refused rewrite stays visible, cut to its own bound (genskip, RCA row 4).
            assert (
                record["rejected_candidate"]
                == CANDIDATE[: CHECK["max_rejected_candidate_characters"]]
            )
            assert record["rejected_candidate_truncated"] is True
    if passes:
        assert harness.enhancer._verify_same_intent(
            harness.calls[0]["user_text"], CANDIDATE, "qwen35-2b", result.lineage
        )
        assert not harness.enhancer._verify_same_intent(
            harness.calls[0]["user_text"], CANDIDATE + " ", "qwen35-2b", result.lineage
        )


@pytest.mark.parametrize("key", [name for name in CHECK if name not in RECORD_BOUNDS])
def test_same_intent_profile_requires_every_value(key):
    raw = dict(CHECK)
    del raw[key]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        SameIntentSettings.model_validate(raw)


@pytest.mark.parametrize("key", RECORD_BOUNDS)
def test_enabled_check_refuses_a_missing_record_bound(key):
    raw = dict(CHECK)
    del raw[key]
    with pytest.raises(ValidationError, match=key):
        SameIntentSettings.model_validate(raw)
    # A disabled check declares neither bound and keeps its identity (no key in the dump).
    off = SameIntentSettings.model_validate(
        {k: v for k, v in CHECK.items() if k not in RECORD_BOUNDS} | {"enabled": False}
    )
    assert off.max_reason_characters is None
    assert not set(RECORD_BOUNDS) & set(off.model_dump())


@pytest.mark.parametrize("key", RECORD_BOUNDS)
@pytest.mark.parametrize("value", [0, -1, 1.5, "10", True, None])
def test_record_bound_rejects_invalid_values(key, value):
    with pytest.raises(ValidationError):
        SameIntentSettings.model_validate(CHECK | {key: value})


@pytest.mark.parametrize("key", RECORD_BOUNDS)
def test_record_bound_override_is_read(key):
    wide = SameIntentSettings.model_validate(CHECK | {key: 4096})
    assert getattr(wide, key) == 4096


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["different", "uncertain"])
async def test_a_refused_rewrite_and_reason_stay_in_the_lineage_in_full_within_the_bounds(verdict):
    check = CHECK | {"max_reason_characters": 4096, "max_rejected_candidate_characters": 4096}

    def reply(kwargs):
        request = json.loads(kwargs["user_text"])
        content = json.dumps(
            {"request_sha256": request["request_sha256"], "verdict": verdict, "reason": REASON}
        )
        return SimpleNamespace(
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            model_identity="qwen35-2b",
        )

    harness = Harness(
        {REWRITE_STAGE: [rewrite(CANDIDATE)], SAME_INTENT_STAGE: [reply]},
        same_intent=check,
        attesting_providers=("local",),
        prompt_text_record=text_record(True, ROOMY),
    )
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == f"same_intent_{verdict}"
    record = result.lineage["same_intent"]
    assert record["verdict"] == verdict
    assert record["reason"] == REASON and record["reason_truncated"] is False
    assert record["rejected_candidate"] == CANDIDATE
    assert record["rejected_candidate_truncated"] is False
    # The hash of the same text stays the existing binding.
    assert (
        result.lineage["candidate_prompt_sha256"] == hashlib.sha256(CANDIDATE.encode()).hexdigest()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["different", "uncertain"])
@pytest.mark.parametrize(
    "text_record",
    [None, text_record(False, ROOMY)],
    ids=["unwired", "flag_off"],
)
async def test_a_refused_rewrite_text_stays_out_of_the_record_without_the_opt_in(
    verdict, text_record
):
    """Decision 567: with the opt-in off only the digest, verdict and reason are recorded."""

    def reply(kwargs):
        request = json.loads(kwargs["user_text"])
        content = json.dumps(
            {"request_sha256": request["request_sha256"], "verdict": verdict, "reason": REASON}
        )
        return SimpleNamespace(
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            model_identity="qwen35-2b",
        )

    harness = Harness(
        {REWRITE_STAGE: [rewrite(CANDIDATE)], SAME_INTENT_STAGE: [reply]},
        same_intent=CHECK | {"max_reason_characters": 4096},
        attesting_providers=("local",),
        prompt_text_record=text_record,
    )
    result = await harness.run()
    record = result.lineage["same_intent"]
    assert record["verdict"] == verdict and record["reason"] == REASON
    assert not {key for key in record if key.startswith("rejected_candidate")}
    assert CANDIDATE not in json.dumps(result.lineage, ensure_ascii=False)
    assert (
        result.lineage["candidate_prompt_sha256"] == hashlib.sha256(CANDIDATE.encode()).hexdigest()
    )


@pytest.mark.asyncio
async def test_a_refused_rewrite_over_the_record_byte_cap_is_named_never_cut():
    check = CHECK | {"max_rejected_candidate_characters": 4096}
    cap = len(CANDIDATE.encode("utf-8")) - 1

    def reply(kwargs):
        request = json.loads(kwargs["user_text"])
        content = json.dumps(
            {"request_sha256": request["request_sha256"], "verdict": "different", "reason": "x"}
        )
        return SimpleNamespace(
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            model_identity="qwen35-2b",
        )

    harness = Harness(
        {REWRITE_STAGE: [rewrite(CANDIDATE)], SAME_INTENT_STAGE: [reply]},
        same_intent=check,
        attesting_providers=("local",),
        prompt_text_record=text_record(True, cap),
    )
    record = (await harness.run()).lineage["same_intent"]
    assert record["rejected_candidate_omitted"] == PROMPT_TEXT_TOO_LARGE
    assert "rejected_candidate" not in record
    assert "rejected_candidate_truncated" not in record


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", [None, 7, ["x"]])
async def test_a_reply_without_a_string_reason_is_refused_and_records_no_text(reason):
    def reply(kwargs):
        request = json.loads(kwargs["user_text"])
        body = {"request_sha256": request["request_sha256"], "verdict": "same"}
        if reason is not None:
            body["reason"] = reason
        content = json.dumps(body)
        return SimpleNamespace(
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            model_identity="qwen35-2b",
        )

    harness = Harness(
        {REWRITE_STAGE: [rewrite(CANDIDATE)], SAME_INTENT_STAGE: [reply]},
        same_intent=CHECK,
        attesting_providers=("local",),
    )
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "same_intent_reply_invalid"
    assert "same_intent" not in result.lineage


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


def test_the_judge_request_keeps_its_wire_spelling_for_every_lane():
    """The Claude call id covers this text, so its key order and verbatim Unicode are fixed."""
    request = same_intent_request("Hai cốc đỏ", CANDIDATE, "a" * 64, 24)
    binding = request["request_sha256"]
    assert same_intent_user_text(request) == (
        '{"original_prompt": "Hai cốc đỏ", "rewritten_prompt": "' + CANDIDATE + '", '
        '"max_reason_characters": 24, "request_sha256": "' + binding + '"}'
    )
    # The bound of the reason is shown to the judge and is no part of what the verdict binds.
    assert same_intent_request("Hai cốc đỏ", CANDIDATE, "a" * 64, 99)["request_sha256"] == binding
    assert same_intent_request("Hai cốc đỏ", CANDIDATE, "b" * 64, 24)["request_sha256"] != binding
