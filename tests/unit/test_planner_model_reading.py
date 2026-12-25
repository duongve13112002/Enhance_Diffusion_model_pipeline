"""T5C: a planner reply that was not trusted still gives a model reading, and its repair says how to
quote.

Fail-closed invariant under test: an untrusted-retrieval keyword is requested only when a planner
reply of this job quoted it as an entity and it occurs verbatim in this prompt; no reply means no
keyword. Binding stays exact: a corrected spelling never binds.

Attack classes: Unicode and spelling (restored accents, case, NFC/NFD), negation, identity and
binding (another prompt, a ledger no model wrote), protocol (frozen requests and records) and
failures (every planner outcome). Every provider and judge is a labelled CPU double; nothing here
is live inference.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import unicodedata
from dataclasses import asdict, replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_pipeline import StageFailureError
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.generation_retrieval import original_prompt_envelope
from image_correction.generation_untrusted_keywords import (
    build_untrusted_plan,
    planner_entity_quotes,
)
from image_correction.requirement_ledger import (
    CoverageVerdict,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    build_structured_requirement_ledger,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerServiceDecision,
    RequirementPlanningInvocation,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_generation_batch_e1_pipeline import INPUT, image
from tests.unit.test_generation_input_edit_intent import planning_source
from tests.unit.test_generation_pipeline_runtime import (
    PLANNER,
    context,
    enabled_references,
    pipeline_settings,
    stages,
)
from tests.unit.test_generation_planner import envelope
from tests.unit.test_generation_untrusted_keywords import judge_replying, settings_with
from tests.unit.test_planner_fresh_attempts import LabelledClaudeDouble

# The shape of job G02: an unaccented prompt whose planner quoted it with restored accents.
PROMPT = "mot co gai dung tren cau vang o ba na, troi nang dep"
VERBATIM = ("mot co gai", "cau vang o ba na", "troi nang dep")
ACCENTED = ("một cô gái", "cầu vàng ở Bà Nà", "trời nắng đẹp")
Outcome = PlannerAttemptOutcome


def reply(excerpts: tuple[str, ...], *, complete: bool = True, kind: str = "entity") -> str:
    """A wire v15 reply of authored entity quotes; it never interprets the prompt."""

    return json.dumps(
        {
            "contract_version": "5",
            "source_selectors": [],
            "coverage_complete": complete,
            "requirements": [
                {"segment": 0, "kind": kind, "excerpt": item, "atomic": True} for item in excerpts
            ],
        },
        ensure_ascii=False,
    )


def contextual_reply(excerpts: tuple[str, ...]) -> str:
    """The same reply under wire v16, whose quotes carry their neighbouring text."""

    return json.dumps(
        {
            "contract_version": "6",
            "stage": "requirement_planning",
            "non_visual": [],
            "source_selectors": [],
            "coverage_complete": True,
            "requirements": [
                {
                    "segment": 0,
                    "kind": "entity",
                    "excerpt": item,
                    "atomic": True,
                    "change_kind": "object_add",
                    "role": "final",
                    "left_context": "",
                    "right_context": "",
                }
                for item in excerpts
            ],
        },
        ensure_ascii=False,
    )


def planner(
    outputs: list[str | PlannerProviderError], *, repair: int = 0, wire: str = "v15"
) -> tuple[Any, LabelledClaudeDouble]:
    provider = LabelledClaudeDouble(outputs)
    service = make_requirement_planner_service(
        primary=provider,
        wire_revision=wire,
        include_source_image=False,
        local_attempts=1,
        max_attempts=1 + repair,
        primary_repair_attempts=repair,
    )
    return service, provider


def rig(service: Any, *, mode: str = "on") -> ProductionGenerationStages:
    settings = enabled_references(
        pipeline_settings(retrieval=settings_with(mode=mode, max_keywords=4))
    )
    built, _, _ = stages(planner=service, settings=settings)
    built._planner_settings = PLANNER.model_copy(
        update={"planner_provider_id": service.primary_provider.descriptor.provider_id}
    )
    return built


async def plan_with(
    outputs: list[str | PlannerProviderError],
    *,
    prompt: str = PROMPT,
    repair: int = 0,
    mode: str = "on",
) -> tuple[Any, ProductionGenerationStages]:
    service, _ = planner(outputs, repair=repair)
    built = rig(service, mode=mode)
    return await built.plan(context(prompt)), built


def digest(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def plan_digest(outcome: Any, provider: LabelledClaudeDouble) -> str:
    """Every request byte, record and keyword of one planned job."""

    keyword_set = outcome.keyword_set
    return digest(
        {
            "requests": [
                [item.system_text, item.user_text, item.response_schema, item.prompt_revision]
                for item in provider.prompts
            ],
            "record": outcome.evidence,
            "ledger": outcome.ledger.sha256,
            "keywords": None if keyword_set is None else asdict(keyword_set),
            "untrusted": outcome.untrusted is not None,
            "judge": outcome.keyword_judge_record,
        }
    )


# (trusted ledger, untrusted_ledger.mode) -> digest of the planned job, printed by this module on
# the source of commit c2c92c65.
FROZEN_PLANS: dict[tuple[bool, str], str] = {
    (True, "on"): "b9efe44c8506b32205b6b45719b126863b003be48ce1924fd8ca9304605e2de6",
    (True, "off"): "b9efe44c8506b32205b6b45719b126863b003be48ce1924fd8ca9304605e2de6",
    (False, "off"): "46800a3b1ca4398df2accafcd7e6b4949385bf08ce06601b437d2b3f206e92aa",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", list(FROZEN_PLANS))
async def test_a_trusted_plan_and_the_off_switch_keep_every_byte(case: tuple[bool, str]) -> None:
    trusted, mode = case
    service, provider = planner([reply(VERBATIM, complete=trusted)])
    outcome = await rig(service, mode=mode).plan(context(PROMPT))
    assert (outcome.ledger.coverage_verdict is CoverageVerdict.TRUSTED) is trusted
    assert outcome.untrusted is None
    assert plan_digest(outcome, provider) == FROZEN_PLANS[case]


# --- the repair turn ----------------------------------------------------------------------


def problems_of(provider: LabelledClaudeDouble) -> list[str]:
    first, repair = provider.prompts
    assert "problems" not in json.loads(first.user_text)
    return json.loads(repair.user_text)["problems"]


async def service_plan(service: Any, prompt: str = PROMPT) -> Any:
    return await service.plan(
        RequirementPlanningInvocation(
            request_id="reading-1",
            allow_cloud=True,
            original_prompt=envelope(prompt),
            enhanced_prompt=None,
            source_image=None,
            edit_instruction=False,
        )
    )


@pytest.mark.asyncio
async def test_a_repair_of_corrected_quotes_states_the_copying_rule_once_and_recovers() -> None:
    service, provider = planner([reply(ACCENTED), reply(VERBATIM)], repair=1)
    result = await service_plan(service)
    problems = problems_of(provider)
    for quote in ACCENTED:
        assert f"segment 0: excerpt {quote!r} is not text from that segment" in problems
    rules = [item for item in problems if "copied character for character" in item]
    assert rules == [problems[-1]]
    for words in ("letters, marks, case and spacing", "Never correct, translate, complete"):
        assert words in rules[0]
    assert rules[0].isascii()  # Language-neutral English, with no example of any script.
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert [item.source.excerpt for item in result.ledger.requirements] == list(VERBATIM)
    assert [item.attempt for item in result.ledger.planner_attempts] == [
        PlannerAttemptKind.NORMAL,
        PlannerAttemptKind.REPAIR,
    ]


@pytest.mark.asyncio
async def test_a_repair_that_corrects_the_spelling_again_stays_untrusted() -> None:
    service, _ = planner([reply(ACCENTED), reply(ACCENTED)], repair=1)
    result = await service_plan(service)
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.ledger.requirements == ()


@pytest.mark.asyncio
async def test_the_contextual_wire_names_the_refused_item_and_states_the_same_rule() -> None:
    outputs = [contextual_reply(ACCENTED), contextual_reply(VERBATIM)]
    service, provider = planner(outputs, repair=1, wire="v16")
    result = await service_plan(service)
    problems = problems_of(provider)
    assert (
        f"segment 0: item 1 ({ACCENTED[1]!r}) with its left_context and right_context is not text "
        "from that segment"
    ) in problems
    assert not any("Contextual quote is unresolved" in item for item in problems)
    assert "copied character for character" in problems[-1]
    assert result.decision is PlannerServiceDecision.COMPLETE


@pytest.mark.asyncio
async def test_a_repair_without_a_refused_quote_does_not_carry_the_rule() -> None:
    service, provider = planner([reply(VERBATIM, complete=False), reply(VERBATIM)], repair=1)
    await service_plan(service)
    assert not any("copied character for character" in item for item in problems_of(provider))


# --- the model reading of the standalone planner ------------------------------------------


@pytest.mark.asyncio
async def test_an_untrusted_standalone_reply_gives_its_entity_quotes_to_retrieval() -> None:
    outcome, built = await plan_with([reply(VERBATIM, complete=False)])
    assert outcome.merged is None and outcome.ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    assert outcome.untrusted is not None and outcome.untrusted.refusal is None
    assert [item.query for item in outcome.keyword_set.requested] == list(VERBATIM)
    # Every quote still waits for the judge: only an affirmed one may be searched.
    assert outcome.untrusted.exposed == {item.keyword_id for item in outcome.keyword_set.keywords}
    for verdict, expected in (("affirmed", 3), ("negated", 0), ("unknown", 0), ("not_plain", 0)):
        built._reference_verifier = judge_replying(verdict)
        judged, record = built._judge_untrusted(context(PROMPT), outcome.untrusted)
        assert len(judged.requested) == expected, verdict
        assert record["judge"]["failure"] is None


@pytest.mark.asyncio
async def test_the_reading_holds_only_entities() -> None:
    entity, scene = (
        json.loads(reply((item,), complete=False, kind=kind))
        for item, kind in ((VERBATIM[0], "entity"), (VERBATIM[2], "global"))
    )
    entity["requirements"] += scene["requirements"]
    service, _ = planner([json.dumps(entity, ensure_ascii=False)])
    ledger = (await service_plan(service)).ledger
    assert len(ledger.requirements) == 2
    assert planner_entity_quotes(ledger) == (VERBATIM[0],)


@pytest.mark.asyncio
async def test_an_edit_with_a_source_image_gives_the_same_reading() -> None:
    service, _ = planner([reply(VERBATIM, complete=False)])
    job = context(PROMPT)
    job = replace(
        job,
        submission=replace(job.submission, input_image=image(INPUT)),
        planning_source=planning_source(),
    )
    outcome = await rig(service).plan(job)
    assert outcome.ledger.edit_job == "edit-v1"
    assert [item.query for item in outcome.keyword_set.requested] == list(VERBATIM)


@pytest.mark.asyncio
async def test_a_denied_entity_is_withheld_by_the_judge() -> None:
    prompt = "a bowl of pho, no scallions"
    outcome, built = await plan_with(
        [reply(("a bowl of pho", "scallions"), complete=False)], prompt=prompt
    )
    built._reference_verifier = judge_replying(
        {"a bowl of pho": "affirmed", "scallions": "negated"}.__getitem__
    )
    judged, _ = built._judge_untrusted(context(prompt), outcome.untrusted)
    assert [item.query for item in judged.requested] == ["a bowl of pho"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "excerpts",
    [
        ACCENTED,
        ("Mot co gai",),
        ("co gái dung",),  # A quote that spans one corrected word.
    ],
)
async def test_a_corrected_quote_never_becomes_a_keyword(excerpts: tuple[str, ...]) -> None:
    outcome, built = await plan_with([reply(excerpts)])
    assert outcome.untrusted.refusal == "no_mentions"
    assert outcome.keyword_set.keywords == ()
    calls: list[dict[str, Any]] = []
    built._reference_verifier = judge_replying("affirmed", calls=calls)
    built._judge_untrusted(context(PROMPT), outcome.untrusted)
    assert calls == []


@pytest.mark.asyncio
async def test_a_corrected_quote_costs_its_neighbour_the_ledger_but_not_its_mention() -> None:
    outcome, _ = await plan_with([reply((VERBATIM[0], ACCENTED[1]))])
    assert outcome.ledger.requirements == ()
    assert outcome.ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    assert [item.query for item in outcome.keyword_set.keywords] == [VERBATIM[0]]
    assert outcome.untrusted.exposed == {item.keyword_id for item in outcome.keyword_set.keywords}


@pytest.mark.asyncio
async def test_a_first_reply_stands_when_its_repair_never_arrives() -> None:
    outage = PlannerProviderError(Outcome.PROVIDER_FAILURE)
    outcome, _ = await plan_with([reply(VERBATIM, complete=False), outage], repair=1)
    assert len(outcome.ledger.planner_attempts) == 2
    assert [item.query for item in outcome.keyword_set.requested] == list(VERBATIM)


@pytest.mark.asyncio
async def test_a_plan_cut_off_by_the_deadline_is_a_missing_reading() -> None:
    """The planner withdrew the first reply's rows, so nothing it quoted is held any more."""

    service, provider = planner([reply(VERBATIM, complete=False)], repair=1)
    answer = provider.complete

    async def second_call_times_out(**kwargs: Any) -> Any:
        if provider.calls:
            raise TimeoutError
        return await answer(**kwargs)

    provider.complete = second_call_times_out  # type: ignore[method-assign]
    outcome = await rig(service).plan(context(PROMPT))
    assert len(outcome.ledger.planner_attempts) == 1
    assert outcome.untrusted.refusal == "model_reading_missing"
    assert outcome.keyword_set.keywords == ()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "output",
    [
        "not JSON",
        *(
            PlannerProviderError(item)
            for item in (
                Outcome.RESPONSE_FAILURE,
                Outcome.DEADLINE_EXCEEDED,
                Outcome.RATE_LIMITED,
                Outcome.SAFETY_BLOCKED,
                Outcome.PROVIDER_FAILURE,
            )
        ),
    ],
    ids=str,
)
async def test_no_readable_reply_is_a_missing_reading_and_no_keyword(output: Any) -> None:
    service, _ = planner([output])
    ledger = (await service_plan(service)).ledger
    assert len(ledger.planner_attempts) == 1 and planner_entity_quotes(ledger) is None
    plan = build_untrusted_plan(
        ledger,
        original=original_prompt_envelope("reading-1", PROMPT),
        settings=settings_with(),
        model_quotes=planner_entity_quotes(ledger),
    )
    assert plan.refusal == "model_reading_missing" and plan.keyword_set.keywords == ()
    # On the runtime such a ledger names no planner, so the stage stops before any retrieval.
    # Decision 1083: a provider's safety refusal stops under its own name.
    refused = getattr(output, "outcome", None) is Outcome.SAFETY_BLOCKED
    service, _ = planner([output])
    with pytest.raises(StageFailureError) as raised:
        await rig(service).plan(context(PROMPT))
    assert raised.value.code == (
        "planner_safety_blocked" if refused else "planner_identity_missing"
    )


def test_a_ledger_no_model_wrote_is_never_a_model_reading() -> None:
    assert planner_entity_quotes(build_structured_requirement_ledger(envelope(PROMPT))) is None


def test_an_nfd_prompt_binds_its_nfc_quote() -> None:
    prompt = unicodedata.normalize("NFD", "một cô gái đứng trên cầu")
    outcome, _ = asyncio.run(plan_with([reply(("một cô gái",), complete=False)], prompt=prompt))
    assert [item.subject for item in outcome.keyword_set.requested] == ["một cô gái"]


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


WORDS_OF_ANY_SCRIPT = st.lists(
    st.text(alphabet="abeouàéđĐAE\u0301\u0323湯丼ก", min_size=1, max_size=5), min_size=2, max_size=6
)
RESPELL = {
    "same": str,
    "upper": str.upper,
    "nfd": lambda text: unicodedata.normalize("NFD", text),
    "accent": lambda text: text + "\u0301",
    "unaccented": lambda text: "".join(
        item for item in unicodedata.normalize("NFD", text) if not unicodedata.combining(item)
    ),
    "wider": lambda text: text + " x",
}


@given(
    words=WORDS_OF_ANY_SCRIPT,
    picks=st.lists(
        st.tuples(st.integers(0, 5), st.integers(1, 3), st.sampled_from(sorted(RESPELL))),
        min_size=1,
        max_size=4,
    ),
)
def test_property_an_untrusted_keyword_always_occurs_verbatim_in_the_prompt(
    words: list[str], picks: list[tuple[int, int, str]]
) -> None:
    prompt = " ".join(words)
    quotes = tuple(
        RESPELL[how](" ".join(words[start % len(words) :][:size])) for start, size, how in picks
    )
    service, _ = planner([reply(quotes, complete=False)])
    ledger = asyncio.run(service_plan(service, prompt)).ledger
    read = planner_entity_quotes(ledger)
    plan = build_untrusted_plan(
        ledger,
        original=original_prompt_envelope("reading-1", prompt),
        settings=settings_with(max_keywords=4),
        model_quotes=read,
    )
    for keyword in plan.keyword_set.keywords:
        assert keyword.source_span is not None
        start, end = keyword.source_span
        written = nfc(prompt[start:end])
        assert written in {nfc(item) for item in quotes} and nfc(prompt).count(written) == 1
        assert keyword.subject is None or keyword.subject == written
    if all(nfc(item) not in nfc(prompt) for item in quotes):
        assert plan.keyword_set.keywords == ()
