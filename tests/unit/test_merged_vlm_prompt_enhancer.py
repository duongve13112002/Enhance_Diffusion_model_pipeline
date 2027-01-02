"""The merged prompt is a candidate that the enhancer's own checks must accept (R3-MERGED-VLM M3a).

Pre-mortem attack class 2 of ``.tmp/agy-work/merged-vlm-m3-pm/REVIEW.md``. The model-written
prompt is untrusted text: it reaches the generator only through
``PromptEnhancer.enhance(merged_candidate=)``
(image-index, budget, ledger and composition checks) and, for edit, through
``check_structured_edit_candidate``. A refused candidate is the plain prompt plus a recorded
reason; the plan and the verdicts of the same call stand. The VLM client, the lease and the
tokenizer are labelled doubles.
"""

# ruff: noqa: RUF001 (fullwidth and non-Latin characters are the fixtures under test)
from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.image_references import EnhancerImageReference
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_equivalence import CANDIDATE_STAGE
from image_correction.merged_vlm_generation import (
    REFERENCE_TEXT_LEAK,
    MergedGenerationPlan,
    MergedGenerationStep,
)
from image_correction.merged_vlm_service import (
    MERGED_VLM_UNAVAILABLE,
    MergedEscalationError,
    MergedStep,
)
from image_correction.prompt_enhancement import check_structured_edit_candidate
from image_correction.prompts import PromptFormat
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderDescriptor, PlannerProviderKind
from tests.support.model_text import FIXTURE_WRITER, reading_job
from tests.unit.merged_vlm_service_doubles import (
    DESCRIPTOR,
    FAST,
    TARGET,
    TransportDouble,
    fast_planning,
    natural,
    oracle,
    service_for,
)
from tests.unit.test_generation_enhancement import GenHarness, attachment
from tests.unit.test_prompt_enhancement_modes import (
    GENERATOR_LIMIT,
    GeneratorTokenizerDouble,
    reply,
    tags_ledger,
    trusted_ledger,
)

ORIGINAL_TAGS = "entity:fox, attribute:red fox, global:twilight"
NEGATED_TAGS = "entity:fox, negative:no hat, global:twilight"
NATURAL = "a red fox, twilight"
NATURAL_ITEMS = (("entity", "fox"), ("attribute", "a red fox"), ("global", "twilight"))


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def check_session_for(harness: GenHarness, descriptor: PlannerProviderDescriptor) -> Any:
    """Labelled double of the dispatch-bound rewrite-check session (``merged_check_session``).

    A VLM check of a merged candidate runs only inside the session the merged service leases for
    the job; the enhancer's own client never serves it. The double replays the harness script
    keyed by the candidate-check stage and records each call as the harness does.
    """

    @asynccontextmanager
    async def open_session(_remaining: float) -> AsyncIterator[Any]:
        harness.entered += 1
        session = SimpleNamespace(descriptor=descriptor, sent=0)

        async def complete(**kwargs: Any) -> Any:
            harness.calls.append({**kwargs, "images": ()})
            content = harness.script[kwargs["stage"]].pop(0)
            if isinstance(content, MergedEscalationError):
                session.sent += int(content.sent)
                raise content
            session.sent += 1
            return SimpleNamespace(
                content=content,
                sha256=hashlib.sha256(content.encode()).hexdigest(),
                model_id=descriptor.model_id,
                call_id=None,
            )

        session.complete = complete
        try:
            yield session
        finally:
            harness.closed += 1

    return open_session


def merged(
    original: str,
    candidate: str | None,
    *,
    harness: GenHarness | None = None,
    structured_only: bool = True,
    fmt: PromptFormat = PromptFormat.TAGS,
    budget: Any = None,
    references: tuple[Any, ...] = (),
    ledger: Any = "default",
    stated: tuple[EnhancerImageReference, ...] = (),
    check_descriptor: PlannerProviderDescriptor = DESCRIPTOR,
    **settings_updates: Any,
) -> tuple[Any, GenHarness]:
    """One merged-candidate check; returns the enhancement result and the scripted harness."""

    harness = harness or GenHarness(**settings_updates)
    if ledger == "default":
        ledger = (
            tags_ledger(original)
            if fmt is PromptFormat.TAGS
            else trusted_ledger(original, NATURAL_ITEMS)
        )
    with reading_job(original):
        result = _run(
            harness.enhancer.enhance(
                original,
                ledger=ledger,
                budget=GeneratorTokenizerDouble() if budget is None else budget,
                generator_identity=GeneratorTokenizerDouble.identity,
                generator_limit=GENERATOR_LIMIT,
                request_id="test",
                original_format=fmt,
                references=references,
                generator_family="flux2",
                merged_candidate=candidate,
                merged_structured_only=structured_only,
                merged_check_session=(
                    None if structured_only else check_session_for(harness, check_descriptor)
                ),
                merged_image_references=None if candidate is None else stated,
                merged_writer_identity=FIXTURE_WRITER,
            )
        )
    return result, harness


# ----------------------------------------------------------------------------- acceptance


def test_a_reordered_candidate_needs_model_evidence_even_with_explicit_tags() -> None:
    candidate = "global:twilight, entity:fox, attribute:red fox"

    result, harness = merged(ORIGINAL_TAGS, candidate, ledger_check="strict")

    assert result.enhanced_prompt is None
    lineage = result.lineage
    assert lineage["verified"] is False
    assert lineage["reason"] == "candidate_ledger_structured_incomplete"
    assert lineage["merged_candidate_check"] == "structured_only"
    assert lineage["calls"] == 0 and lineage["verification_calls"] == 0
    assert harness.entered == 0 and harness.calls == []


def test_the_unchanged_original_is_accepted_as_proven_preservation() -> None:
    result, harness = merged(NATURAL, NATURAL, fmt=PromptFormat.NATURAL_LANGUAGE)

    assert result.enhanced_prompt == NATURAL and result.lineage["reason"] == "preservation_proven"
    assert harness.calls == []


# ----------------------------------------------------------------------------- hallucination


def test_candidate_check_structured_only_rejects_hallucinated_entity() -> None:
    # The strict check (the equivalence of R-187): a gained entity is not the user's request.
    candidate = "entity:fox, attribute:red fox, global:twilight, entity:golden dragon sword"

    result, harness = merged(ORIGINAL_TAGS, candidate, ledger_check="strict")

    assert result.enhanced_prompt is None
    assert result.lineage["enhancement_status"] == "fallback"
    assert result.lineage["reason"] == "candidate_ledger_structured_incomplete"
    assert result.lineage["verified"] is False and harness.calls == []


def test_an_additive_policy_cannot_supply_missing_model_readings() -> None:
    candidate = "entity:fox, attribute:red fox, global:twilight, entity:collar"

    result, _harness = merged(ORIGINAL_TAGS, candidate, ledger_check="additive")

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_structured_incomplete"


@pytest.mark.parametrize("check", ["strict", "additive"])
def test_candidate_check_rejects_negation_omission_prompt(check: str) -> None:
    candidate = "entity:fox, global:twilight"

    result, harness = merged(NEGATED_TAGS, candidate, ledger_check=check)

    assert result.enhanced_prompt is None and harness.calls == []
    assert result.lineage["enhancement_status"] == "fallback"


@pytest.mark.parametrize("check", ["strict", "additive"])
def test_candidate_check_rejects_negation_inversion_prompt(check: str) -> None:
    # "no hat" turned into a hat.
    candidate = "entity:fox, entity:hat, global:twilight"

    result, harness = merged(NEGATED_TAGS, candidate, ledger_check=check)

    assert result.enhanced_prompt is None and harness.calls == []


def test_a_natural_language_rewrite_cannot_be_covered_by_the_structured_ledger() -> None:
    # Free text has no explicit kinds: structured_only falls back instead of asking a model.
    candidate = "A young red fox at twilight, with a silver collar."

    result, harness = merged(NATURAL, candidate, fmt=PromptFormat.NATURAL_LANGUAGE)

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_structured_incomplete"
    assert harness.entered == 0 and harness.calls == []


def test_the_merged_check_extracts_once_and_refuses_added_requirements() -> None:
    candidate = "a red fox, twilight, a silver collar"
    items = (*NATURAL_ITEMS, ("entity", "collar"), ("attribute", "a silver collar"))
    payload = json.loads(reply(items))
    # Explicit gold participants: the retained attribute still binds fox; the addition binds collar.
    payload["requirements"][1]["depends_on"] = [0]
    payload["requirements"][4]["depends_on"] = [3]
    harness = GenHarness({CANDIDATE_STAGE: [json.dumps(payload)]})

    result, harness = merged(
        NATURAL,
        candidate,
        harness=harness,
        structured_only=False,
        fmt=PromptFormat.NATURAL_LANGUAGE,
    )

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_requirements_differ"
    assert result.lineage["merged_candidate_check"] == "structured_then_vlm"
    assert len(harness.calls) == 1 and harness.calls[0]["stage"] == CANDIDATE_STAGE
    assert harness.calls[0]["images"] == () and harness.entered == harness.closed == 1


@pytest.mark.parametrize(
    ("provider", "bound"),
    [
        (PlannerProviderKind.CLAUDE, 1947),
        (PlannerProviderKind.GEMINI, 2103),
        (PlannerProviderKind.OPENAI, 2509),
    ],
)
@pytest.mark.parametrize(
    ("code", "reason", "sent"),
    [
        (PlannerEscalationFailureCode.BUDGET_EXHAUSTED, "candidate_check_budget_exhausted", False),
        (
            PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
            "candidate_check_budget_exhausted",
            False,
        ),
        (
            PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
            "candidate_check_budget_exhausted",
            False,
        ),
        (PlannerEscalationFailureCode.OUTPUT_TRUNCATED, "candidate_check_output_truncated", True),
        (cast(PlannerEscalationFailureCode, "future_refusal"), "fixture_provider_refused", False),
        (None, "fixture_provider_refused", False),
    ],
)
def test_merged_check_distinguishes_budget_refusal_from_cut_reply(
    provider: PlannerProviderKind,
    bound: int,
    code: PlannerEscalationFailureCode | None,
    reason: str,
    sent: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider_id = provider.value
    refusal = MergedEscalationError(
        "fixture_provider_refused",
        PlannerAttemptOutcome.RESPONSE_FAILURE if sent else PlannerAttemptOutcome.PROVIDER_FAILURE,
        escalation_failure_code=code,
        sent=sent,
    )
    harness = GenHarness({CANDIDATE_STAGE: [refusal]})
    limits = harness.enhancer._limits
    assert limits is not None
    monkeypatch.setattr(
        harness.enhancer,
        "_limits",
        replace(limits, merged_check_output_tokens={provider_id: bound}),
    )
    result, _ = merged(
        NATURAL,
        "a red fox at twilight",
        harness=harness,
        structured_only=False,
        fmt=PromptFormat.NATURAL_LANGUAGE,
        check_descriptor=DESCRIPTOR.model_copy(
            update={"provider_id": provider_id, "provider_kind": provider}
        ),
    )

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == reason
    assert result.lineage["verification_calls"] == int(sent)
    if code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED:
        assert result.lineage["candidate_check_output_bound"] == {
            "provider_id": provider_id,
            "max_output_tokens": bound,
        }
    else:
        assert "candidate_check_output_bound" not in result.lineage


def test_merged_check_still_accepts_a_reply_with_the_same_requirements() -> None:
    candidate = "twilight, a red fox"
    bindings = {1: (0,)}
    harness = GenHarness({CANDIDATE_STAGE: [reply(NATURAL_ITEMS, bindings=bindings)]})

    result, _ = merged(
        NATURAL,
        candidate,
        harness=harness,
        structured_only=False,
        fmt=PromptFormat.NATURAL_LANGUAGE,
        ledger=trusted_ledger(NATURAL, NATURAL_ITEMS, bindings=bindings),
    )

    assert result.enhanced_prompt == candidate
    assert result.lineage["verified"] is True
    assert result.lineage["verification_calls"] == 1
    assert "candidate_check_output_bound" not in result.lineage


def test_the_vlm_check_still_rejects_a_negation_the_candidate_dropped() -> None:
    original = "a red fox, no hat, twilight"
    harness = GenHarness({CANDIDATE_STAGE: [reply((("entity", "fox"), ("global", "twilight")))]})

    result, harness = merged(
        original,
        "a red fox at twilight",
        harness=harness,
        structured_only=False,
        fmt=PromptFormat.NATURAL_LANGUAGE,
        ledger=trusted_ledger(
            original,
            (
                ("entity", "fox"),
                ("attribute", "a red fox"),
                ("entity", "hat"),
                ("negative", "no hat", 2),
                ("global", "twilight"),
            ),
        ),
    )

    assert result.enhanced_prompt is None and len(harness.calls) == 1


# ----------------------------------------------------------------------------- budget and indexes


def test_candidate_check_rejects_token_budget_overflow() -> None:
    result, _ = merged(
        ORIGINAL_TAGS, ORIGINAL_TAGS + ", entity:collar", budget=GeneratorTokenizerDouble(count=65)
    )

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "generator_token_budget_overflow"


def test_candidate_check_rejects_a_candidate_the_budget_cannot_measure() -> None:
    result, _ = merged(ORIGINAL_TAGS, ORIGINAL_TAGS, budget=GeneratorTokenizerDouble(count=0))

    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "generator_token_budget_invalid"


@pytest.mark.parametrize("token", ["<image2>", "image 2", "Picture 3"])
def test_candidate_check_rejects_image_index_tokens(token: str) -> None:
    candidate = f"entity:fox, attribute:red fox, global:twilight, global:{token}"

    result, harness = merged(ORIGINAL_TAGS, candidate)

    assert result.enhanced_prompt is None
    assert result.lineage["reason"].startswith("candidate_")
    assert "image_index" in result.lineage["reason"]
    assert harness.calls == []


@pytest.mark.parametrize(
    ("stated", "count", "reason"),
    [
        (
            EnhancerImageReference(index=1, quote="ảnh thứ nhất"),
            2,
            "candidate_contains_image_index",
        ),
        (
            EnhancerImageReference(index=3, quote="ảnh thứ nhất"),
            2,
            "candidate_image_index_unbound",
        ),
        (
            EnhancerImageReference(index=1, quote="Bild eins"),
            2,
            "candidate_image_reference_invalid",
        ),
    ],
)
def test_candidate_check_reads_the_numbers_the_merged_reply_stated(
    stated: EnhancerImageReference, count: int, reason: str
) -> None:
    candidate = "entity:fox, attribute:red fox, global:twilight, global:như ảnh thứ nhất"
    references = tuple(attachment(n) for n in range(1, count + 1))

    result, harness = merged(ORIGINAL_TAGS, candidate, references=references, stated=(stated,))

    assert result.enhanced_prompt is None and result.lineage["reason"] == reason
    assert harness.calls == []


def test_a_merged_candidate_and_its_stated_references_go_together() -> None:
    harness = GenHarness()

    async def call(**extra: Any) -> Any:
        return await harness.enhancer.enhance(
            ORIGINAL_TAGS,
            ledger=tags_ledger(ORIGINAL_TAGS),
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="test",
            generator_family="flux2",
            original_format=PromptFormat.TAGS,
            **extra,
        )

    with pytest.raises(ValueError, match="merged_image_references go with a merged candidate"):
        _run(call(merged_candidate=ORIGINAL_TAGS))
    with pytest.raises(ValueError, match="merged_image_references go with a merged candidate"):
        _run(call(merged_image_references=()))


def test_an_original_that_names_an_image_index_never_reaches_the_candidate_check() -> None:
    original = "entity:fox, global:image 1"

    result, harness = merged(original, original)

    assert result.enhanced_prompt is None
    assert result.lineage["reason"].startswith("original_prompt_")
    assert harness.calls == []


# ----------------------------------------------------------------------------- fallback meaning


def test_candidate_check_structured_only_makes_zero_vlm_calls() -> None:
    candidates = [
        "entity:fox",
        "global:<image_1>",
        ORIGINAL_TAGS,
        ORIGINAL_TAGS + ", entity:collar",
        "free text with no kinds at all",
        "",
    ]
    harness = GenHarness()

    for candidate in candidates:
        result, _ = merged(ORIGINAL_TAGS, candidate, harness=harness)
        assert result.lineage["calls"] == 0 and result.lineage["verification_calls"] == 0

    assert harness.entered == 0 and harness.closed == 0 and harness.calls == []


def test_candidate_rejection_falls_back_to_plain_prompt_and_keeps_no_accepted_evidence() -> None:
    result, _ = merged(ORIGINAL_TAGS, "entity:dragon", ledger_check="strict")

    lineage = result.lineage
    assert result.enhanced_prompt is None and lineage["enhancement_status"] == "fallback"
    assert lineage["enhanced_prompt_sha256"] is None and lineage["verified"] is False
    assert lineage["added_details"] == [] and lineage["composed_prompt_sha256"] is None
    assert lineage["candidate_prompt_sha256"] is not None  # the received text stays digest-bound


def test_a_merged_candidate_needs_generation_settings_and_no_caller_prompt() -> None:
    harness = GenHarness()

    async def call(**extra: Any) -> Any:
        return await harness.enhancer.enhance(
            ORIGINAL_TAGS,
            ledger=tags_ledger(ORIGINAL_TAGS),
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="test",
            generator_family="flux2",
            original_format=PromptFormat.TAGS,
            merged_candidate=ORIGINAL_TAGS,
            merged_image_references=(),
            **extra,
        )

    with pytest.raises(ValueError, match="merged candidate needs generation settings"):
        _run(call(supplied=ORIGINAL_TAGS))


# ----------------------------------------------------------------------------- reference text leak

PHO = RetrievedConcept("pho_bo", "Pho bo", "Beef noodle soup of Hanoi, served with herbs.")
PLAIN = RetrievedConcept("cat", "Cat", "A domestic cat.")


def _plan_with(
    prompt: str,
    original: str,
    concepts: list[RetrievedConcept],
    *,
    leak_bytes: int = 24,
    **settings_updates: Any,
) -> MergedGenerationPlan:
    gold = {item.concept_id: "wanted" for item in concepts}
    transport = TransportDouble(default=oracle(gold, prompt=prompt))
    service = service_for(transport, planning=fast_planning(), **{**FAST, **settings_updates})
    # Labelled explicit catalogue fixture. Production never retrieves from raw prose.
    outcome = _run(
        service.run(
            MergedStep(
                mode="generate",
                job_id="job-1",
                original=natural(original),
                enhanced=None,
                source_image=None,
                concepts=tuple(concepts),
                target=TARGET,
                allow_cloud=False,
                escalation_job_id=None,
                edit_instruction=False,
            )
        )
    )
    return MergedGenerationPlan(
        outcome, tuple(concepts), service.authoring_descriptor(outcome.call), leak_bytes
    )


@pytest.mark.parametrize(
    "leak",
    [
        "Steaming pho bo matching pho_bo at a Hanoi street stall",
        "Steaming PHO_BO at a stall",
        "A stall. Beef noodle soup of Hanoi, served with herbs.",
        "Pho　BO: beef noodle soup of hanoi,   served with herbs.",
    ],
)
def test_candidate_check_rejects_reference_metadata_leak(leak: str) -> None:
    plan = _plan_with(leak, "a bowl of soup", [PHO])

    assert plan.outcome.prompt == leak and plan.outcome.failure is None
    assert plan.candidate_prompt is None
    assert plan.fallback_reason == REFERENCE_TEXT_LEAK
    # The plan and the verdicts of the same call stand: only the prompt is refused.
    assert plan.outcome.ledger_trusted and plan.call.reply is not None


def test_generation_candidate_refuses_an_accent_dropped_reference_copy() -> None:
    concept = RetrievedConcept(
        "vi_pho", "Phở bò", "Phở bò là món súp bún thịt bò nổi tiếng của Hà Nội"
    )
    copy = "Pho bo la mon sup bun thit bo noi tieng cua Ha Noi"
    plan = _plan_with(copy, "a bowl of soup", [concept])

    assert plan.outcome.prompt == copy and plan.outcome.failure is None
    assert plan.candidate_prompt is None
    assert plan.fallback_reason == REFERENCE_TEXT_LEAK


ZH_CAT = RetrievedConcept("zh_cat", "红猫", "红色的猫身材小巧毛发柔软，喜欢在沙发上睡觉。")
TH_CAT = RetrievedConcept("th_cat", "แมวแดง", "แมวสีแดงตัวเล็กขนนุ่มชอบนอนบนโซฟาในห้องนั่งเล่น")
JA_CAT = RetrievedConcept(
    "ja_cat", "赤猫", "赤い猫は小柄で毛がやわらかく、ソファの上で眠るのが好きです。"
)


@pytest.mark.parametrize(
    ("concept", "leak"),
    [
        (ZH_CAT, "一只红色的猫身材小巧毛发柔软坐在沙发上"),
        (TH_CAT, "ภาพแมวสีแดงตัวเล็กขนนุ่มชอบนอนบนโซฟาบนพื้น"),
        (JA_CAT, "赤い猫は小柄で毛がやわらかくソファに座る"),
    ],
)
def test_candidate_check_rejects_reference_text_in_scripts_without_spaces(
    concept: RetrievedConcept, leak: str
) -> None:
    plan = _plan_with(leak, "a pet at home", [concept])

    assert plan.outcome.prompt == leak and plan.candidate_prompt is None
    assert plan.fallback_reason == REFERENCE_TEXT_LEAK


def test_candidate_check_compares_the_description_the_model_was_shown() -> None:
    # Cut to 30 characters, the model saw "Beef noodle soup of Hanoi, ser".
    cut = {"description_max_characters": 30}
    copies = (
        "A stall. Beef noodle soup of Hanoi, ser",
        "A stall. Beef noodle soup of Hanoi - ser",
        "A stall: BEEF NOODLE SOUP OF HANOI, SER.",
    )

    for copy in copies:
        plan = _plan_with(copy, "a bowl of soup", [PHO], **cut)
        assert plan.candidate_prompt is None and plan.fallback_reason == REFERENCE_TEXT_LEAK
    # The part of the description after the cut was never shown to the model.
    unseen = _plan_with("A stall. served with herbs and lime wedges", "a bowl", [PHO], **cut)
    assert unseen.candidate_prompt is not None
    broth = RetrievedConcept(
        "broth_c",
        "Broth",
        "Clear beef broth simmered overnight, then ladled over rice noodles with fresh basil.",
    )
    tail = "A bowl. ladled over rice noodles with fresh basil"
    hidden = _plan_with(tail, "a bowl", [broth], description_max_characters=30)
    full = _plan_with(tail, "a bowl", [broth], description_max_characters=600)
    assert hidden.candidate_prompt == tail
    assert full.candidate_prompt is None and full.fallback_reason == REFERENCE_TEXT_LEAK


def test_the_leak_span_is_the_profile_value() -> None:
    copy = "A stall. Beef noodle soup of Hanoi, served with herbs."

    assert _plan_with(copy, "a bowl of soup", [PHO], leak_bytes=24).candidate_prompt is None
    assert _plan_with(copy, "a bowl of soup", [PHO], leak_bytes=500).candidate_prompt == copy
    with pytest.raises(ValueError, match="leak_min_span_bytes"):
        MergedGenerationStep(
            service=service_for(TransportDouble(), planning=fast_planning(), **FAST),
            candidate_check="structured_only",
            leak_min_span_bytes=0,
        )


def test_naming_a_concept_in_any_script_is_not_a_leak() -> None:
    names = (
        (ZH_CAT, "一只红色的猫坐在沙发上"),
        (TH_CAT, "แมวสีส้มนั่งอยู่บนเก้าอี้"),
        (JA_CAT, "赤い猫がソファの上にいる"),
        (PHO, "A bowl of Pho bo at dusk"),
    )

    for concept, prompt in names:
        plan = _plan_with(prompt, "a pet at home", [concept])
        assert plan.candidate_prompt == prompt and plan.fallback_reason == MERGED_VLM_UNAVAILABLE


def test_a_clean_rewrite_and_a_user_written_marker_are_not_a_leak() -> None:
    clean = _plan_with("A steaming bowl of beef pho at a stall", "a bowl of pho", [PHO])
    user_wrote_it = _plan_with("A bowl of pho_bo, steaming", "pho_bo", [PHO])
    plain_word = _plan_with("A cat on a sofa", "a feline", [PLAIN])

    assert clean.candidate_prompt == "A steaming bowl of beef pho at a stall"
    assert clean.fallback_reason == MERGED_VLM_UNAVAILABLE
    assert user_wrote_it.candidate_prompt == "A bowl of pho_bo, steaming"
    # An all-letter id is an ordinary word, not an internal key.
    assert plain_word.candidate_prompt == "A cat on a sofa"


def test_a_failed_call_has_no_candidate_and_the_unavailable_reason() -> None:
    transport = TransportDouble(default=RuntimeError("socket closed"))
    service = service_for(transport, planning=fast_planning(), **FAST)
    step = MergedGenerationStep(
        service=service,
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )

    plan = _run(
        step.plan(
            job_id="job-1",
            original=natural("a bowl of soup"),
            target=TARGET,
            allow_cloud=False,
            escalation_job_id=None,
        )
    )

    assert plan.candidate_prompt is None and plan.fallback_reason == MERGED_VLM_UNAVAILABLE


# ----------------------------------------------------------------------------- edit candidate


def test_the_edit_candidate_check_requires_model_evidence_for_a_changed_prompt() -> None:
    ledger = tags_ledger(ORIGINAL_TAGS)

    same = check_structured_edit_candidate(ORIGINAL_TAGS, original=ORIGINAL_TAGS, ledger=ledger)
    reordered = check_structured_edit_candidate(
        "global:twilight, entity:fox, attribute:red fox",
        original=ORIGINAL_TAGS,
        ledger=ledger,
        original_format=PromptFormat.TAGS,
    )
    gained = check_structured_edit_candidate(
        ORIGINAL_TAGS + ", entity:collar",
        original=ORIGINAL_TAGS,
        ledger=ledger,
        original_format=PromptFormat.TAGS,
    )
    free_text = check_structured_edit_candidate("a fox", original=ORIGINAL_TAGS, ledger=ledger)

    assert same == (True, "preservation_proven")
    assert reordered == (False, "candidate_ledger_structured_incomplete")
    assert gained[0] is False and free_text[0] is False


def test_the_edit_candidate_check_refuses_an_untrusted_original_ledger() -> None:
    ledger = trusted_ledger(NATURAL, NATURAL_ITEMS)
    bad = check_structured_edit_candidate(NATURAL, original="another prompt", ledger=ledger)

    assert bad == (False, "ledger_prompt_mismatch")


# ----------------------------------------------------------------------------- property 2

ORIGINAL_ITEMS = ["entity:fox", "attribute:red fox", "global:twilight"]
EXTRA_ITEMS = [
    "entity:collar",
    "attribute:silver collar",
    "entity:dragon sword",
    "negative:no hat",
    "global:<image_1>",
    "global:picture 2",
]


@settings(max_examples=120, deadline=None)
@given(
    kept=st.lists(st.sampled_from(ORIGINAL_ITEMS), unique=True),
    extra=st.lists(st.sampled_from(EXTRA_ITEMS), unique=True),
    tokens=st.sampled_from([4, 64, 65]),
    check=st.sampled_from(["strict", "additive"]),
    shuffle=st.randoms(use_true_random=False),
)
def test_candidate_check_is_strictly_subsumed_by_the_ledger(
    kept: list[str], extra: list[str], tokens: int, check: str, shuffle: Any
) -> None:
    items = [*kept, *extra]
    shuffle.shuffle(items)
    candidate = ", ".join(items)
    harness = GenHarness(ledger_check=check)

    result, _ = merged(
        ORIGINAL_TAGS,
        candidate,
        harness=harness,
        budget=GeneratorTokenizerDouble(count=tokens),
    )

    nothing_lost = set(ORIGINAL_ITEMS) <= set(kept)
    # Only exact emitted wire tags are recognized by code; prose readings come from the model.
    has_index = "global:<image1>" in extra or "global:Picture 2" in extra
    accepted = result.enhanced_prompt is not None
    if accepted:
        # Independent oracle: nothing the user asked for is lost, no roster token, in budget.
        assert nothing_lost and not has_index and tokens <= GENERATOR_LIMIT
        assert result.enhanced_prompt == candidate and result.lineage["verified"] is True
        if check == "strict":
            assert not extra
    else:
        assert result.lineage["enhancement_status"] == "fallback"
        assert result.lineage["verified"] is False
    if not nothing_lost or has_index or tokens > GENERATOR_LIMIT or not items:
        assert not accepted
    # Never a model call, whatever the candidate.
    assert harness.calls == [] and harness.entered == 0
