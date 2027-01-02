"""Approved-reference retrieval while the planner ledger is untrusted (decisions 531, 532).

Fail-closed invariant under test: an untrusted ledger never yields a pass; a segment whose
request denies it is never requested, retrieved or sent; no reference is sent without its
approval record. The attack rows come from the Gemini pre-mortem
(``.tmp/retrieval-untrusted/premortem-gemini.md``). Labelled doubles only; nothing here is live
inference.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concept_mentions import normalize_query
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_keyword_gate import KeywordGate, surface_refusal
from image_correction.generation_pipeline import GenerationSubmission, PlanOutcome
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    VerifierReply,
)
from image_correction.generation_retrieval import original_prompt_envelope
from image_correction.generation_untrusted_keywords import (
    JUDGE_TEMPLATE_ID,
    PROMPT_WINDOW_LIMIT,
    JudgeOutcome,
    UntrustedRetrievalPlan,
    apply_judgement,
    build_untrusted_plan,
    judge_segments,
    judgement_record,
)
from image_correction.requirement_ledger import CoverageVerdict
from tests.unit import test_generation_pipeline_runtime as runtime
from tests.unit.auto_reference_doubles import NOW, Ref
from tests.unit.generation_acceptance_doubles import count_ledger, tags_ledger
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service, pipeline_settings
from tests.unit.test_generation_pipeline_failures import finished
from tests.unit.test_generation_retrieval import (
    UNTRUSTED_LEDGER,
    Service,
    _client,
    retrieval_settings,
)

State = GenerationJobState
PHO = "Một bát phở bò nóng có hành lá, thịt tái và chanh, đặt trên bàn gỗ ở quán vỉa hè."
# Labelled model quotations for these fixed test requests; no prose parser is used.
SCRIPTED_QUOTES = {
    PHO: (
        "Một bát phở bò nóng có hành lá",
        "thịt tái và chanh",
        "đặt trên bàn gỗ",
        "ở quán vỉa hè",
    ),
    "a red cat, a blue hat": ("a red cat", "a blue hat"),
    "a red cat, a blue hat, a green bag": ("a red cat", "a blue hat", "a green bag"),
    "Một bát phở bò, không có hành": ("Một bát phở bò", "không có hành"),
    "Serve pho with scallions on the side. Actually, do not include scallions.": (
        "Serve pho with scallions on the side",
        "Actually, do not include scallions",
    ),
    "pho with no scallions, onions, or lime": ("pho with no scallions", "onions", "or lime"),
    "Một bát phở không hành, tiêu, ớt và chanh": ("Một bát phở không hành", "tiêu", "ớt và chanh"),
    "Vẽ phở. Đừng có hành. Một con mèo": ("Vẽ phở", "Đừng có hành", "Một con mèo"),
}


def settings_with(**block: Any) -> Any:
    """Retrieval settings whose ``untrusted_ledger`` block carries ``block`` overrides."""

    merged = {**UNTRUSTED_LEDGER, **block}
    return retrieval_settings(max_keywords=4, untrusted_ledger=merged)


def windows(**updates: Any) -> dict[str, Any]:
    return {**UNTRUSTED_LEDGER["windows"], **updates}


def ledger_for(prompt: str) -> Any:
    _, base = tags_ledger("entity:cat, entity:hat")
    return base.model_copy(
        update={
            "coverage_verdict": CoverageVerdict.NEEDS_REVIEW,
            "original_prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        }
    )


def real_ledger_for(prompt: str, excerpt: str) -> Any:
    """A ledger that survives a JSON round trip (the resume path re-validates it): the real
    planner-ledger code over ``excerpt``, left at ``needs_review`` like an incomplete reply."""

    _, ledger = count_ledger(prompt, (("entity", excerpt),), readings={}, tags=("en",))
    return ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})


def plan_of(
    prompt: str, settings: Any | None = None, ledger: Any | None = None
) -> UntrustedRetrievalPlan:
    chosen = settings or settings_with(max_keywords=4)
    return build_untrusted_plan(
        ledger or ledger_for(prompt),
        original=original_prompt_envelope("job-1", prompt),
        settings=chosen,
        model_quotes=SCRIPTED_QUOTES.get(prompt, (prompt,)),
    )


def requested(plan: UntrustedRetrievalPlan) -> list[str]:
    return [item.query for item in plan.keyword_set.requested]


def judge_replying(
    verdicts: Callable[[str], str] | str,
    *,
    mutate: Callable[[dict[str, Any]], Any] | None = None,
    calls: list[dict[str, Any]] | None = None,
) -> Callable[..., VerifierReply]:
    """A labelled scripted VLM: answers each listed segment by ``verdicts`` (text -> verdict)."""

    def ask(**kwargs: Any) -> VerifierReply:
        if calls is not None:
            calls.append(kwargs)
        payload = json.loads(kwargs["user_text"])
        body: Any = {
            "request_sha256": payload["request_sha256"],
            "verdicts": [
                {
                    "id": item["id"],
                    "verdict": verdicts if isinstance(verdicts, str) else verdicts(item["text"]),
                }
                for item in payload["segments"]
            ],
        }
        if mutate is not None:
            body = mutate(body)
        content = body if isinstance(body, str) else json.dumps(body)
        return VerifierReply(content, hashlib.sha256(content.encode()).hexdigest(), "judge-1")

    return ask


def run_judge(
    plan: UntrustedRetrievalPlan, prompt: str, verifier: Any, **updates: Any
) -> JudgeOutcome:
    values: dict[str, Any] = {
        "prompt": prompt,
        "exposed": plan.exposed,
        "verifier": verifier,
        "owner_run_id": "job-1",
        "timeout_seconds": 20,
        "remaining_seconds": lambda: 100.0,
        "cancelled": lambda: False,
    }
    values.update(updates)
    return judge_segments(plan.keyword_set, **values)


def settle(plan: UntrustedRetrievalPlan, outcome: JudgeOutcome, policy: Any = "exclude") -> Any:
    """The keyword set the retrieval request is built from, as the pipeline applies the verdicts."""

    return apply_judgement(plan.keyword_set, outcome, exposed=plan.exposed, unknown_policy=policy)


# --- segments: the raw prompt, the cue scopes, the surface rules --------------------------


def test_the_gen_vn_02_prompt_gets_a_segment_keyword_bound_to_the_untrusted_ledger() -> None:
    """S25: the smoke-517 prompt shape searches the user's own words, not nothing."""

    plan = plan_of(PHO)
    first = plan.keyword_set.keywords[0]
    assert plan.refusal is None and first.status == "request"
    # The query is the service's normal form (folded); the roster subject keeps the user's casing.
    assert first.query == "một bát phở bò nóng có hành lá" and first.source == "original"
    assert first.subject == "Một bát phở bò nóng có hành lá"
    assert plan.keyword_set.ledger_sha256 == ledger_for(PHO).sha256
    assert plan.keyword_set.keyword_source == "original"  # P0-3: the profile's own value
    assert plan.keyword_set.failure is None and plan.keyword_set.cap_reasons == ()


def test_a_profile_with_the_enhanced_keyword_source_keeps_its_value() -> None:
    """P0-3: ``retrieve_generation_references`` compares the set's source with the profile's."""

    chosen = retrieval_settings(
        max_keywords=4,
        keyword_source="original_plus_caller_enhanced",
        enhanced_keyword_budget_calls=1,
    )
    assert plan_of(PHO, chosen).keyword_set.keyword_source == "original_plus_caller_enhanced"


@pytest.mark.parametrize(
    ("prompt", "denied"),
    [
        ("Một bát phở không hành nóng hổi", "hành"),  # ATK-NEG-01
        ("Một bát phở bò, không có hành", "hành"),  # ATK-NEG-02
        ("Một bát phở, hành thì không", "hành"),  # ATK-NEG-03
        ("phở nhưng không bò", "bò"),  # ATK-NEG-06
        ("Một bát phở bò, kh​ông hành", "hành"),  # ATK-UNI-02: ZWSP inside the cue
        ("Một bát phở bò, kh‍ông hành", "hành"),  # ZWJ inside the cue
        ("không thể không có hành", "hành"),  # ATK-NEG-07: a double negation stays excluded
        ("0 bowls of pho with zero scallions", "scallions"),  # ATK-NEG-08
        ("a bowl of pho without scallions", "scallions"),
        ("pho, no scallions", "scallions"),
    ],
)
def test_a_negated_scope_is_requested_only_when_the_judge_affirms_it(
    prompt: str, denied: str
) -> None:
    """No word list reads the negation (decisions 576, 577): the judge's verdict decides."""

    plan = plan_of(prompt)
    assert plan.keyword_set.excluded == () and plan.exposed
    assert plan.exposed == {item.keyword_id for item in plan.keyword_set.keywords}
    judge = judge_replying(lambda text: {"một bát phở bò": "affirmed"}.get(text, "negated"))
    for policy in ("exclude", "retrieve_unverified"):
        final = settle(plan, run_judge(plan, prompt, judge), policy)
        assert all(denied not in item.query for item in final.requested), policy
        assert all(denied not in (item.subject or "") for item in final.requested), policy
    everything = settle(plan, run_judge(plan, prompt, judge_replying("negated")))
    assert everything.requested == ()


def test_a_negation_in_a_later_sentence_is_left_to_the_judge() -> None:
    """ATK-NEG-04/05: the segment is requested only if the judge affirms it."""

    prompt = "Serve pho with scallions on the side. Actually, do not include scallions."
    plan = plan_of(prompt, settings_with(max_keywords=4))
    assert "serve pho with scallions on the side" in requested(plan)
    judged = run_judge(plan, prompt, judge_replying(lambda text: "negated"))
    final = settle(plan, judged)
    assert final.requested == ()


def test_numeric_text_is_preserved_and_the_model_decides_its_meaning() -> None:
    keyword = plan_of("2 bowls of pho").keyword_set.keywords[0]
    assert keyword.query == "2 bowls of pho" and keyword.subject == "2 bowls of pho"
    # A spelled number is no word list's business any more (decisions 576, 589): the judge's
    # ``not_plain`` verdict keeps the segment out of the roster.
    spelled = "two bowls of pho"
    plan = plan_of(spelled)
    final = settle(plan, run_judge(plan, spelled, judge_replying("not_plain")))
    assert final.requested == () and final.cap_reasons == ()
    (refused,) = final.keywords
    assert refused.status == "query_unsupported" and refused.refusal_code == "judge_not_plain"


def test_mixed_scripts_reach_the_model_without_a_shape_veto() -> None:

    plan = plan_of("pho 湯")
    assert [item.status for item in plan.keyword_set.keywords] == ["request"]
    assert plan.keyword_set.keywords[0].subject == "pho 湯"


def test_thai_reaches_the_model_without_a_language_allowlist() -> None:
    plan = plan_of("ก๋วยเตี๋ยว ไม่ใส่หัวหอม", retrieval_settings(max_keywords=4))
    assert [item.status for item in plan.keyword_set.keywords] == ["request"]


def test_an_unread_script_is_decided_by_the_judge_not_by_a_word_list() -> None:
    """ATK-NEG-09 (S27): every segment goes to the judge; no cue table decides a clause."""

    prompt = "ก๋วยเตี๋ยว ไม่ใส่หัวหอม"
    plan = plan_of(prompt)
    assert len(requested(plan)) == 1
    final = settle(plan, run_judge(plan, prompt, judge_replying("unknown")))
    assert final.requested == () and final.cap_reasons == ("negation_scope_unproven",)
    negated = settle(plan, run_judge(plan, prompt, judge_replying("negated")))
    assert negated.requested == ()


def test_a_prompt_over_the_window_limit_is_refused_not_truncated() -> None:
    """P2-2: the limit is a profile value; an over-limit job searches nothing."""

    plan = plan_of(PHO, settings_with(windows=windows(max_windows=3)))
    assert plan.refusal == PROMPT_WINDOW_LIMIT and plan.keyword_set.keywords == ()
    assert plan_of(PHO, settings_with(windows=windows(max_windows=256))).refusal is None


def test_segments_beyond_max_keywords_are_not_requested_and_duplicates_are_dropped() -> None:
    capped = plan_of(
        "a red cat, a blue hat, a green bag", settings_with(max_keywords=1)
    ).keyword_set
    assert [item.status for item in capped.keywords] == [
        "request",
        "keyword_limit_exceeded",
        "keyword_limit_exceeded",
    ]
    ambiguous = build_untrusted_plan(
        ledger_for("a red cat, a red cat"),
        original=original_prompt_envelope("job-1", "a red cat, a red cat"),
        settings=settings_with(),
        model_quotes=("a red cat",),
    )
    assert ambiguous.refusal == "model_quote_unbound" and not ambiguous.keyword_set.keywords


def test_a_ledger_bound_to_another_prompt_is_refused() -> None:
    with pytest.raises(ValueError, match="not bound"):
        build_untrusted_plan(
            ledger_for("another prompt"),
            original=original_prompt_envelope("job-1", PHO),
            settings=settings_with(),
        )


def test_missing_model_quotes_refuse_before_any_keyword_or_judge_request() -> None:
    plan = build_untrusted_plan(
        ledger_for(PHO), original=original_prompt_envelope("job-1", PHO), settings=settings_with()
    )
    assert plan.refusal == "model_reading_missing" and not plan.keyword_set.keywords
    calls = []
    assert run_judge(plan, PHO, judge_replying("affirmed", calls=calls)) == JudgeOutcome({}, None)
    assert calls == []


def test_surface_refusal_is_the_gate_without_its_reference_rules() -> None:
    gate = KeywordGate(max_characters=40)
    assert surface_refusal("Một bát phở bò", gate) is None
    assert surface_refusal("two bowls of pho", gate) is None  # no numeral rule
    # No denial word is read (G5): the planner item and the second reader decide a denial.
    assert surface_refusal("no onions", gate) is None
    assert surface_refusal("x" * 41, gate) == "text_too_long"
    assert surface_refusal("pho 湯", gate) is None
    assert surface_refusal("pho​", gate) == "control_character"
    assert surface_refusal("   ", gate) is not None
    assert surface_refusal("ﬁsh", gate) is None


# --- the negation judge ------------------------------------------------------------------


def judged(prompt: str, verdicts: Callable[[str], str] | str, policy: Any = "exclude") -> Any:
    plan = plan_of(prompt, settings_with(max_keywords=4))
    outcome = run_judge(plan, prompt, judge_replying(verdicts))
    return plan, outcome, settle(plan, outcome, policy)


def test_an_affirmed_segment_stays_requested_and_a_negated_one_leaves_without_a_cap() -> None:
    prompt = "a red cat, a blue hat"
    _, outcome, final = judged(
        prompt, {"a red cat": "affirmed", "a blue hat": "negated"}.__getitem__
    )
    assert [item.query for item in final.requested] == ["a red cat"]
    assert outcome.failure is None and outcome.calls == 1 and outcome.model == "judge-1"
    assert final.cap_reasons == () and {r.reason for r in final.excluded} == {"negated_by_judge"}


@pytest.mark.parametrize("policy", ["exclude", "retrieve_unverified"])
def test_an_unknown_verdict_requests_nothing_under_either_policy_and_always_caps(
    policy: str,
) -> None:
    """Every segment is negation-exposed, so only an explicit ``affirmed`` requests it."""

    _, _, final = judged("a red cat", "unknown", policy)
    assert final.requested == ()
    assert final.cap_reasons == ("negation_scope_unproven",)


def test_a_negated_verdict_excludes_under_every_policy() -> None:
    for policy in ("exclude", "retrieve_unverified"):
        final = judged("a red cat", "negated", policy)[2]
        assert final.requested == () and final.cap_reasons == ()
        assert [item.reason for item in final.excluded] == ["negated_by_judge"]


def reply_defects() -> list[tuple[str, Callable[[dict[str, Any]], Any]]]:
    return [
        ("not json", lambda body: "not json"),
        ("array", lambda body: "[]"),
        ("wrong digest", lambda body: {**body, "request_sha256": "0" * 64}),
        ("extra key", lambda body: {**body, "note": "x"}),
        ("missing key", lambda body: {"verdicts": body["verdicts"]}),
        ("no verdicts", lambda body: {**body, "verdicts": []}),
        ("invented id", lambda body: {**body, "verdicts": [{"id": "N99", "verdict": "affirmed"}]}),
        (
            "duplicate id",
            lambda body: {**body, "verdicts": body["verdicts"] * 2},
        ),
        (
            "unknown verdict word",
            lambda body: {**body, "verdicts": [{"id": "N1", "verdict": "yes"}]},
        ),
        (
            "extra entry key",
            lambda body: {
                **body,
                "verdicts": [{"id": "N1", "verdict": "affirmed", "reason": "x"}],
            },
        ),
        (
            "duplicate json key",
            lambda body: (
                f'{{"request_sha256": "{body["request_sha256"]}", '
                f'"request_sha256": "{body["request_sha256"]}", "verdicts": []}}'
            ),
        ),
    ]


@pytest.mark.parametrize(("name", "mutate"), reply_defects(), ids=[n for n, _ in reply_defects()])
def test_an_invalid_judge_reply_admits_nothing(name: str, mutate: Callable[..., Any]) -> None:
    """ATK-BIND-01: only one strictly valid, digest-bound reply can affirm a segment."""

    prompt = "a red cat"
    plan = plan_of(prompt)
    outcome = run_judge(plan, prompt, judge_replying("affirmed", mutate=mutate))
    assert outcome.verdicts is None and outcome.failure == "judge_reply_invalid"
    final = settle(plan, outcome)
    assert final.requested == () and final.cap_reasons == ("negation_scope_unproven",)


def test_an_unbound_reply_is_refused() -> None:
    prompt = "a red cat"
    plan = plan_of(prompt)

    def unbound(**_: Any) -> VerifierReply:
        return VerifierReply("{}", "0" * 64, "judge-1")

    assert run_judge(plan, prompt, unbound).failure == "judge_reply_unbound"


@pytest.mark.parametrize(
    "failing",
    [
        None,
        lambda **_: (_ for _ in ()).throw(RuntimeError("boom")),
        lambda **_: (_ for _ in ()).throw(ReferenceVerifierError("vlm_timeout")),
    ],
    ids=["no verifier", "raises", "verifier error"],
)
def test_a_failed_judge_call_retrieves_nothing_and_caps(failing: Any) -> None:
    """ATK-CYC-01 and PM answer Q2: a failure never reads as an affirmation."""

    prompt = "a red cat"
    plan = plan_of(prompt)
    outcome = run_judge(plan, prompt, failing)
    assert outcome.verdicts is None and outcome.failure is not None
    final = settle(plan, outcome)
    assert final.requested == () and final.cap_reasons == ("negation_scope_unproven",)


def test_a_cancelled_or_out_of_time_job_asks_nothing() -> None:
    prompt = "a red cat"
    plan = plan_of(prompt)
    calls: list[dict[str, Any]] = []
    verifier = judge_replying("affirmed", calls=calls)
    assert run_judge(plan, prompt, verifier, cancelled=lambda: True).failure == "judge_cancelled"
    assert run_judge(plan, prompt, verifier, remaining_seconds=lambda: 0.0).failure == (
        "judge_stage_deadline"
    )
    assert calls == []


def test_the_judge_is_bound_to_the_prompt_and_nothing_is_asked_without_a_segment() -> None:
    plan = plan_of("a red cat")
    calls: list[dict[str, Any]] = []
    verifier = judge_replying("affirmed", calls=calls)
    assert run_judge(plan, "another prompt", verifier).failure == "judge_failed"
    # A segment the surface rules refuse is never requested, so nothing is asked.
    empty = plan_of("pho\x07")
    assert empty.keyword_set.requested == ()
    assert run_judge(empty, "pho\x07", verifier) == JudgeOutcome({}, None)
    assert calls == []


def test_the_judge_sees_the_whole_request_as_data_and_one_bounded_call() -> None:
    prompt = "a red cat, a blue hat"
    plan = plan_of(prompt)
    calls: list[dict[str, Any]] = []
    run_judge(plan, prompt, judge_replying("affirmed", calls=calls), timeout_seconds=7)
    assert len(calls) == 1 and calls[0]["images"] == ()
    payload = json.loads(calls[0]["user_text"])
    assert payload["request_text"] == prompt
    assert [item["text"] for item in payload["segments"]] == ["a red cat", "a blue hat"]
    assert calls[0]["timeout_seconds"] == 7.0
    assert calls[0]["response_schema"]["properties"]["verdicts"]["maxItems"] == 2


# A comma or coordinator list after a negation cue (Sonnet review F1): the list tail is a
# separate clause, so no cue table reaches it; the judge decides, told it is negation-exposed.
LIST_PROMPTS = [
    ("pho with no scallions, onions, or lime", ["onions", "or lime"]),
    ("Một bát phở không hành, tiêu, ớt và chanh", ["tiêu", "ớt và chanh"]),
]
FAILING_JUDGES = [
    None,
    lambda **_: (_ for _ in ()).throw(RuntimeError("boom")),
    lambda **_: (_ for _ in ()).throw(ReferenceVerifierError("vlm_timeout")),
]


@pytest.mark.parametrize(("prompt", "tail"), LIST_PROMPTS)
def test_every_member_of_a_list_after_a_cue_reaches_the_judge_as_negation_exposed(
    prompt: str, tail: list[str]
) -> None:
    plan = plan_of(prompt)
    assert all(member in requested(plan) for member in tail)
    assert plan.exposed == {item.keyword_id for item in plan.keyword_set.requested}
    calls: list[dict[str, Any]] = []
    run_judge(plan, prompt, judge_replying("affirmed", calls=calls))
    segments = json.loads(calls[0]["user_text"])["segments"]
    assert len(segments) == len(plan.keyword_set.requested) >= 3
    assert all(item["negation_exposed"] is True for item in segments)


@pytest.mark.parametrize("policy", ["exclude", "retrieve_unverified"])
@pytest.mark.parametrize(("prompt", "tail"), LIST_PROMPTS)
def test_a_negated_unknown_or_failed_verdict_retrieves_no_list_member(
    prompt: str, tail: list[str], policy: str
) -> None:
    """Decision 532 under both policies: only an explicit ``affirmed`` requests an exposed one."""

    plan = plan_of(prompt)
    for verdicts in ("negated", "unknown"):
        outcome = run_judge(plan, prompt, judge_replying(verdicts))
        assert settle(plan, outcome, policy).requested == (), verdicts
    for failing in FAILING_JUDGES:
        outcome = run_judge(plan, prompt, failing)
        assert outcome.verdicts is None
        assert settle(plan, outcome, policy).requested == ()
    affirmed = settle(plan, run_judge(plan, prompt, judge_replying("affirmed")), policy)
    assert [item.query for item in affirmed.requested] == requested(plan)


def test_every_segment_is_exposed_so_a_plain_sentence_gets_no_unverified_retrieval() -> None:
    prompt = "Vẽ phở. Đừng có hành. Một con mèo"
    plan = plan_of(prompt)
    assert [item.query for item in plan.keyword_set.keywords] == [
        "vẽ phở",
        "đừng có hành",
        "một con mèo",
    ]
    assert plan.exposed == {item.keyword_id for item in plan.keyword_set.keywords}
    plain = plan_of("a red cat")
    assert plain.exposed == {item.keyword_id for item in plain.keyword_set.keywords} != frozenset()
    assert (
        settle(
            plain, run_judge(plain, "a red cat", judge_replying("unknown")), "retrieve_unverified"
        ).requested
        == ()
    )


@pytest.mark.parametrize("cue", ["no", "without", "không", "sans", "ไม่"])
@given(
    members=st.lists(
        st.sampled_from(["scallions", "onions", "lime", "hành", "tiêu", "cat"]),
        min_size=1,
        max_size=4,
        unique=True,
    ),
    joiner=st.sampled_from([", ", " and ", ", or ", "; "]),
    policy=st.sampled_from(["exclude", "retrieve_unverified"]),
)
def test_property_no_list_member_after_a_cue_is_requested_without_an_affirmed_verdict(
    cue: str, members: list[str], joiner: str, policy: str
) -> None:
    prompt = f"pho {cue} " + joiner.join(members)
    plan = plan_of(prompt)
    if plan.refusal is not None or not plan.keyword_set.keywords:
        return
    # No word list decides which segment is exposed: every one is.
    assert plan.exposed == {item.keyword_id for item in plan.keyword_set.keywords}
    for verdict in ("negated", "unknown"):
        outcome = run_judge(plan, prompt, judge_replying(verdict))
        final = settle(plan, outcome, policy)
        assert all(item.keyword_id not in plan.exposed for item in final.requested)
    final = settle(plan, run_judge(plan, prompt, None), policy)
    assert all(item.keyword_id not in plan.exposed for item in final.requested)


def test_two_segments_that_fail_ingress_are_deduplicated_by_their_raw_text() -> None:
    """Gemini P3-1: a segment with no query is recorded under its raw text."""

    # A whole model quote remains one candidate, with no code segmentation or reconstruction.
    twin = plan_of("pho . pho ")
    assert [item.status for item in twin.keyword_set.keywords] == ["query_unsupported"]
    assert twin.keyword_set.excluded == ()
    apart = plan_of("pho . pho ")
    assert [item.status for item in apart.keyword_set.keywords] == ["query_unsupported"]
    assert apart.keyword_set.excluded == ()


def test_the_record_is_payload_free_and_names_the_template() -> None:
    plan, outcome, final = judged(
        "a red cat, a blue hat", {"a red cat": "affirmed", "a blue hat": "negated"}.__getitem__
    )
    record = judgement_record(plan.keyword_set, final, outcome, policy="exclude")
    assert record["ledger_mode"] == "untrusted_prompt_segments"
    assert record["judge"]["template_id"] == JUDGE_TEMPLATE_ID
    assert record["asked"] == 2 and record["requested"] == 1
    assert record["judge"]["verdicts"] == {"G1": "affirmed", "G2": "negated"}
    assert "red cat" not in json.dumps(record)


# --- the invariant, as properties --------------------------------------------------------

WORDS = [
    "pho",
    "bowl",
    "cat",
    "hat",
    "no",
    "not",
    "without",
    "never",
    "zero",
    "0",
    "two",
    "2",
    "không",
    "chẳng",
    "chưa",
    "phở",
    "hành",
    "bò",
    "free",
    "less",
    "non",
    "nor",
    "none",
    "kh​ông",
    "ไม่",
    "猫",
    "无",
    ",",
    ".",
    ";",
    "but",
    "nhưng",
]
VERDICTS = st.sampled_from(["affirmed", "negated", "unknown"])


@given(
    words=st.lists(st.sampled_from(WORDS), min_size=1, max_size=14),
    verdicts=st.lists(VERDICTS, min_size=4, max_size=4),
    policy=st.sampled_from(["exclude", "retrieve_unverified"]),
)
def test_property_only_affirmed_cue_free_segments_are_requested(
    words: list[str], verdicts: list[str], policy: str
) -> None:
    """A requested segment carries no denial cue and, under ``exclude``, was affirmed; a
    ``negated`` verdict is never requested under any policy; the job is capped when any asked
    segment was not affirmed."""

    prompt = " ".join(words)
    settings = settings_with(max_keywords=4)
    try:
        plan = plan_of(prompt, settings)
    except ValueError:
        return  # an envelope the prompt contract refuses (for example only separators)
    if plan.refusal is not None:
        assert plan.keyword_set.keywords == ()
        return
    gate = KeywordGate(max_characters=128)
    asked = list(plan.keyword_set.requested)
    assert all(surface_refusal(item.query, gate) is None for item in asked)
    verdict_by_text = {item.query: verdicts[number % 4] for number, item in enumerate(asked)}
    outcome = run_judge(plan, prompt, judge_replying(lambda text: verdict_by_text[text]))
    final = settle(plan, outcome, policy)
    for item in final.requested:
        assert verdict_by_text[item.query] != "negated"
        assert policy == "retrieve_unverified" or verdict_by_text[item.query] == "affirmed"
        # A negation-exposed segment is requested only on an explicit affirmation (decision 532).
        assert verdict_by_text[item.query] == "affirmed" or not any(
            keyword.keyword_id in plan.exposed and keyword.query == item.query
            for keyword in plan.keyword_set.keywords
        )
    if "unknown" in verdict_by_text.values():
        # The plan itself may add caps (an unsupported segment, an unreadable clause).
        assert "negation_scope_unproven" in final.cap_reasons


@given(prompt=st.text(max_size=60))
def test_property_a_requested_segment_passes_the_surface_rules_for_any_prompt(prompt: str) -> None:
    try:
        plan = plan_of(prompt, settings_with(max_keywords=4))
    except ValueError:
        return
    gate = KeywordGate(max_characters=128)
    folded = normalize_query(prompt).text.casefold()
    for item in plan.keyword_set.requested:
        assert surface_refusal(item.query, gate) is None
        # Every subject word is the user's own text (the subject joins words with plain spaces).
        assert item.subject
        assert all(word in folded for word in item.subject.casefold().split())


# --- the pipeline path --------------------------------------------------------------------


def untrusted_pipeline(
    tmp_path: Path,
    prompt: str,
    *,
    judge: Callable[..., VerifierReply] | None,
    refs: dict[str, list[Ref]] | None = None,
    block: dict[str, Any] | None = None,
    retrieval: Any = None,
) -> tuple[Any, ScriptedStages, Service, Any]:
    settings, stages, service, plan = untrusted_stages(
        prompt, judge=judge, refs=refs, block=block, retrieval=retrieval
    )
    built = make_service(tmp_path, stages, settings=settings, clock=lambda: NOW, sleep=_no_sleep)
    return built[0], stages, service, plan


def untrusted_stages(
    prompt: str,
    *,
    judge: Callable[..., VerifierReply] | None,
    refs: dict[str, list[Ref]] | None = None,
    block: dict[str, Any] | None = None,
    retrieval: Any = None,
    ledger: Any = None,
) -> tuple[Any, ScriptedStages, Service, Any]:
    chosen = retrieval or settings_with(**(block or {}))
    chosen_ledger = ledger or ledger_for(prompt)
    plan = plan_of(prompt, chosen, chosen_ledger)
    service = Service(refs if refs is not None else {"segment-1": [Ref("pho-1", raw=0.9)]})
    settings = pipeline_settings(retrieval=chosen)
    stages = ScriptedStages(settings, retrieval_client_factory=lambda: _client(service))
    stages.plan_override = PlanOutcome(
        chosen_ledger, plan.keyword_set, "qwen", "qwen-planner", untrusted=plan
    )
    stages.negation_judge = judge
    return settings, stages, service, plan


async def _no_sleep(_seconds: float) -> None:
    return None


@pytest.mark.asyncio
async def test_the_gen_vn_02_job_sends_the_approved_reference_and_stays_unverified(
    tmp_path: Path,
) -> None:
    """The finish line: references > 0 with an untrusted ledger, never a pass (S25, 531)."""

    service, stages, knowledge, _ = untrusted_pipeline(
        tmp_path, PHO, judge=judge_replying("affirmed")
    )
    job = await finished(service, prompt=PHO, n=1)
    record = job.record
    assert job.state is State.COMPLETED_UNVERIFIED and job.state is not State.COMPLETED
    assert "ledger_untrusted" in record["caps"]
    assert "reference_not_assignable" not in record["caps"]  # P0-1
    assert "enhancement_timeout" not in record["caps"]  # P0-2
    assert record["retrieval"]["references"] == 1, record["retrieval"]
    assert record["retrieval"]["status"] == "references"
    assert record["retrieval"]["untrusted"]["ledger_mode"] == "untrusted_prompt_segments"
    assert record["prompt"]["send_references"] is True
    _call, prompt, sent = stages.calls["generate_args"][0]
    assert len(sent) == 1 and "Image 1" in prompt
    assert stages.calls["accept_args"][0]["references"] == ()
    names = stages.names()
    assert "retrieve" in names and "untrusted_prompt" in names
    assert "prepare_prompt" not in names and "fallback_prompt" not in names
    body = json.loads(knowledge.requests[0].content)
    assert [item["query"] for item in body["keywords"]] == ["một bát phở bò nóng có hành lá"]
    assert body["ledger_sha256"] == ledger_for(PHO).sha256
    await service.aclose()


@pytest.mark.asyncio
async def test_catalogue_route_never_searches_an_unjudged_partial_ledger(tmp_path: Path) -> None:
    """This stage double supplies no bound judgement before catalogue selection."""

    from tests.unit.route_a_doubles import selection_settings

    chosen = retrieval_settings(
        max_keywords=4,
        untrusted_ledger=UNTRUSTED_LEDGER,
        concept_selection=selection_settings(),
    )
    service, stages, _knowledge, _ = untrusted_pipeline(
        tmp_path, PHO, judge=judge_replying("affirmed"), retrieval=chosen
    )
    job = await finished(service, prompt=PHO, n=1)
    assert "select_concepts" not in stages.names()
    assert job.record["concept_selection"] == {"status": "skipped", "reason": "ledger_untrusted"}
    assert job.record["retrieval"]["references"] == 0
    assert job.state is State.COMPLETED_UNVERIFIED
    await service.aclose()


@pytest.mark.asyncio
async def test_a_negated_scallion_is_never_searched_or_sent(tmp_path: Path) -> None:
    """The finish line: "phở bò, không có hành" retrieves no scallion reference."""

    prompt = "Một bát phở bò, không có hành"
    service, _stages, knowledge, _ = untrusted_pipeline(
        tmp_path,
        prompt,
        judge=judge_replying(
            {"một bát phở bò": "affirmed", "không có hành": "negated"}.__getitem__
        ),
    )
    job = await finished(service, prompt=prompt, n=1)
    queries = [
        item["query"]
        for request in knowledge.requests
        if request.content
        for item in json.loads(request.content).get("keywords", [])
    ]
    assert queries == ["một bát phở bò"] and not any("hành" in text for text in queries)
    assert job.state is State.COMPLETED_UNVERIFIED
    await service.aclose()


@pytest.mark.asyncio
async def test_a_judge_that_negates_every_segment_calls_no_knowledge_service(
    tmp_path: Path,
) -> None:
    prompt = "Serve pho with scallions on the side. Actually, do not include scallions."
    service, _stages, knowledge, _ = untrusted_pipeline(
        tmp_path, prompt, judge=judge_replying("negated")
    )
    job = await finished(service, prompt=prompt, n=1)
    assert knowledge.requests == []
    assert job.record["retrieval"]["references"] == 0
    assert job.state is State.COMPLETED_UNVERIFIED and "ledger_untrusted" in job.record["caps"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_dead_judge_retrieves_nothing_and_caps_the_job(tmp_path: Path) -> None:
    service, _stages, knowledge, _ = untrusted_pipeline(tmp_path, PHO, judge=None)
    job = await finished(service, prompt=PHO, n=1)
    assert knowledge.requests == [] and job.state is State.COMPLETED_UNVERIFIED
    assert {"ledger_untrusted", "negation_scope_unproven"} <= set(job.record["caps"])
    assert job.record["retrieval"]["untrusted"]["judge"]["failure"] == "judge_unavailable"
    await service.aclose()


@pytest.mark.asyncio
async def test_an_over_limit_prompt_is_refused_visibly(tmp_path: Path) -> None:
    """P2-2 and S25: the shortfall is a recorded cap, not a silent zero."""

    service, stages, knowledge, _ = untrusted_pipeline(
        tmp_path, PHO, judge=judge_replying("affirmed"), block={"windows": windows(max_windows=3)}
    )
    job = await finished(service, prompt=PHO, n=1)
    assert "retrieve" not in stages.names() and knowledge.requests == []
    assert job.record["retrieval"] == {
        "status": "unavailable",
        "cause": "window_limit_exceeded",
        "ledger_mode": "untrusted_prompt_segments",
    }
    assert {"ledger_untrusted", "retrieval_unavailable"} <= set(job.record["caps"])
    await service.aclose()


@pytest.mark.asyncio
async def test_the_off_switch_keeps_the_old_skip(tmp_path: Path) -> None:
    """``mode: off`` plans nothing untrusted: the old skip stands."""

    chosen = settings_with(mode="off")
    settings = pipeline_settings(retrieval=chosen)
    no_client: Any = lambda: None  # noqa: E731
    stages = ScriptedStages(settings, retrieval_client_factory=no_client)
    stages.plan_override = PlanOutcome(ledger_for(PHO), None, "qwen", "qwen-planner")
    service = make_service(tmp_path, stages, settings=settings, clock=lambda: NOW, sleep=_no_sleep)[
        0
    ]
    job = await finished(service, prompt=PHO, n=1)
    assert job.record["retrieval"] == {"status": "skipped", "reason": "ledger_untrusted"}
    assert "retrieve" not in stages.names()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_resumed_untrusted_job_still_sends_its_retrieved_references(
    tmp_path: Path,
) -> None:
    """ATK-ID-03: a restart before the prompt was stored rebuilds the roster from the stored
    retrieval record; the restored plan carries no untrusted flag and must not drop them."""

    from tests.unit.test_generation_resume_pipeline import crash, restart

    prompt = "hot beef pho"
    judge = judge_replying("affirmed")
    ledger = real_ledger_for(prompt, prompt)
    settings, first, _, _ = untrusted_stages(prompt, judge=judge, ledger=ledger)
    crashed = await crash(
        tmp_path,
        at="prepare",
        n=1,
        settings=settings,
        stages=first,
        submission=GenerationSubmission(prompt=prompt, n=1),
        service_kwargs={"clock": lambda: NOW, "sleep": _no_sleep},
    )
    assert "untrusted_prompt" in first.names()
    _, second, _, _ = untrusted_stages(prompt, judge=judge, ledger=ledger)
    restarted, second, _ = await restart(
        crashed, tmp_path, stages=second, clock=lambda: NOW, sleep=_no_sleep
    )
    job = crashed.store.get_job(crashed.job_id)
    assert job is not None
    assert job.state is State.COMPLETED_UNVERIFIED, job.record.get("failure")
    assert "plan" not in second.names() and "retrieve" not in second.names()
    assert "untrusted_prompt" in second.names() and "prepare_prompt" not in second.names()
    (_call, prompt, sent) = second.calls["generate_args"][0]
    assert len(sent) == 1 and "Image 1" in prompt
    assert "ledger_untrusted" in job.record["caps"]
    await restarted.aclose()


def test_the_untrusted_plan_is_a_frozen_value() -> None:
    plan = plan_of("a red cat")
    with pytest.raises(AttributeError):
        plan.refusal = "x"  # type: ignore[misc]
    assert replace(plan, refusal="x").refusal == "x"
    assert isinstance(plan.keyword_set.keywords, tuple)


def test_the_prompt_contract_mirrors_the_code_owned_judge_template() -> None:
    import re

    from image_correction.generation_untrusted_keywords import (
        _JUDGE_SYSTEM,
        JUDGE_TEMPLATE_SHA256,
    )

    root = Path(__file__).resolve().parents[2]
    document = (root / "prompts" / "vlm" / "generation-untrusted-negation-judge.md").read_text(
        encoding="utf-8"
    )
    match = re.search(r"## System text V01[^\n]*\n\n```text\n(.*?)\n```", document, re.DOTALL)
    assert match is not None and match.group(1) == _JUDGE_SYSTEM
    expected = hashlib.sha256(f"{JUDGE_TEMPLATE_ID}\0{_JUDGE_SYSTEM}".encode()).hexdigest()
    assert expected == JUDGE_TEMPLATE_SHA256 and expected in document
    readme = (root / "prompts" / "README.md").read_text(encoding="utf-8")
    assert "GENERATION_UNTRUSTED_NEGATION_JUDGE_V01" in readme


# --- the real runtime's prompt stage (ATK-ROST-01) ------------------------------------------


@pytest.mark.asyncio
async def test_the_runtime_appends_the_roster_and_never_runs_the_enhancer() -> None:

    enhancer = runtime.FakeEnhancer()
    built, _, _ = runtime.stages(enhancer=enhancer)
    records, images = runtime.references_and_images()
    outcome = await built.untrusted_prompt(runtime.context(), runtime.tags_plan(), records, images)
    assert outcome.send_references and outcome.enhanced_prompt is None
    assert outcome.cap_reasons == () and enhancer.calls == []
    assert outcome.generator_prompt.splitlines()[1:] == [
        "Image 1 shows the hat1.",
        "Image 2 shows the hat2.",
    ]
    assert outcome.lineage["skipped"] == "ledger_untrusted"


@pytest.mark.asyncio
async def test_a_prompt_naming_an_image_index_drops_the_untrusted_references_with_one_cap() -> None:

    built, _, _ = runtime.stages(enhancer=runtime.FakeEnhancer())
    records, images = runtime.references_and_images()
    outcome = await built.untrusted_prompt(
        runtime.context("entity:hat, put it in image 2"), runtime.tags_plan(), records, images
    )
    assert not outcome.send_references
    assert outcome.cap_reasons == ("prompt_image_index_conflict",)
    assert outcome.lineage["roster"] == {"style": "image_n", "sent": []}
