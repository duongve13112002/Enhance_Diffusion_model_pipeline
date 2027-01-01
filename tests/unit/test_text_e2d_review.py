"""T-E2d attempt 2: the findings of the two reviews, one test group per finding.

R1-1 a repair that drops an unbound text must not read "no text was asked" (planner and merged
route); R1-2 a ``text`` tag on any kind that does not bind refuses the reply; R1-3 an excerpt that
also occurs elsewhere is placed (exact case, then quoted) before it is ambiguous, and an ambiguous
text refuses the whole reply; R1-4 strict judging is
bounded in time; R1-6 the two surviving mutants; R1-7 a request text must cut no word; R1-8 the
opposite-polarity containment in both directions; Gemini F-02 equal lenient keys merge.

Unresolved text is counted alongside the existing binding refusals. A readable repair that
re-establishes visual coverage can still leave text unverified.

English, Vietnamese and Chinese; no keyword table; the merged-VLM Claude route is the labelled
``RouteDouble`` and the planner provider a scripted double (never live evidence).
"""

# Quote characters and decomposed letters are the test data here, not typos.

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.merged_vlm_repair import REPAIR_CHANGED_TEXT
from image_correction.requirement_ledger import (
    _DEPENDENT_KINDS,
    BLOCKING_PLANNER_ISSUES,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptOutcome,
    carry_unbound_text,
    ledger_from_planner_payload,
    resolve_planner_payload,
    text_baseline,
)
from image_correction.requirement_planner import _reply_text_carriers
from image_correction.text_carriers import occurs_on_unit_boundary
from image_correction.text_check import ReaderReading, TextExpectation, judge_text
from image_correction.text_expectations import plan_text_expectations
from tests.support.planner_payload import current_planner_reply
from tests.unit.test_merged_vlm_repair_edit_flag import (
    RUNNERS,
    Runner,
    arm,
    item,
    per_request,
    route_for,
    run,
)
from tests.unit.test_merged_vlm_repair_edit_flag import reply as raw_merged_reply
from tests.unit.test_text_binding import (
    DOOR,
    HEAD,
    MERGED_PROMPT,
    NO_ENTITY,
    OPEN_NOW,
    PROVIDERS,
    SIGN,
    TEXT,
    codes,
    diagnostic_codes,
    entry,
    env,
    invocation,
    ledger,
    payload,
    planned,
    planner_service,
    reply_json,
    stray,
    text_item,
    trusted,
)

# Two tags for one span are a blocking conflict, so the first reply is repaired; unlike the
# fixture of test_text_binding, neither tag is ``text``, so the conflict itself counts no text.
CONFLICT = (
    item("hat", "entity", change_kind="attribute"),
    item("hat", "entity", change_kind="style"),
)
LIMITS: dict[str, Any] = {"max_expected_texts": 8, "max_expected_text_characters": 200}
PROVIDER_IDS = pytest.mark.parametrize("provider", ["claude", "qwen"])


def plan(prompt: str, value: Any, **extra: Any) -> Any:
    return plan_text_expectations(ledger=value, prompt=prompt, **{**LIMITS, **extra})


def tight_ledger(text: str, items: list[Any]) -> Any:
    """A ledger under a strict coverage rule: any uncovered word run needs review."""

    return ledger_from_planner_payload(
        edit_instruction=False,
        original=env(text),
        enhanced=None,
        payload=payload(items, prompt=text),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        order_verdicts=None,
    )


# --- R1-1: a repair that drops an unbound text keeps the trace ------------------------------------

BAD_TEXT = stray(
    "ĐANG MỞ", "identity", TEXT, depends_on=NO_ENTITY
)  # a translated text: not in the prompt
SIGN_ENTITY = entry("OPEN NOW", "entity")


def reply(*items: dict[str, Any], authored: bool = True):
    rows = current_planner_reply({"requirements": items})["requirements"]
    return raw_merged_reply(*rows, authored=authored)


@PROVIDER_IDS
def test_r1_1_a_repair_that_drops_an_unbound_text_still_reads_unverified(provider: str) -> None:
    first = [*HEAD, BAD_TEXT, SIGN_ENTITY]
    second = [*HEAD, SIGN_ENTITY, DOOR]
    result = planned(provider, first, second)
    assert trusted(result.ledger), "the repaired plan itself is clean"
    assert result.ledger.unbound_text_items == 1
    outcome = plan(SIGN, result.ledger)
    assert outcome.status == "problems" and outcome.problems == ("text_planner_unbound",)


@PROVIDER_IDS
def test_r1_1_a_repair_that_keeps_the_unbound_text_stays_refused(provider: str) -> None:
    first = [*HEAD, BAD_TEXT, SIGN_ENTITY]
    result = planned(provider, first, [*HEAD, BAD_TEXT, SIGN_ENTITY, DOOR])
    assert not trusted(result.ledger) and result.ledger.requirements == ()
    assert "planner_binding_unbound" in diagnostic_codes(result)
    assert result.ledger.unbound_text_items == 1
    assert plan(SIGN, result.ledger).status == "planner_unavailable"


@PROVIDER_IDS
def test_r1_1_two_unbound_texts_kept_by_the_repair_stay_refused(provider: str) -> None:
    other = entry(
        "EXIT", "identity", TEXT, depends_on=NO_ENTITY
    )  # a second text that does not bind
    first = [*HEAD, BAD_TEXT, other, SIGN_ENTITY]
    result = planned(provider, first, [*HEAD, BAD_TEXT, other, SIGN_ENTITY, DOOR])
    assert not trusted(result.ledger) and result.ledger.requirements == ()
    assert "planner_binding_unbound" in diagnostic_codes(result)
    assert result.ledger.unbound_text_items == 2


@PROVIDER_IDS
def test_r1_1_a_repair_that_binds_the_text_the_first_reply_could_not_is_still_held(
    provider: str,
) -> None:
    # The first reply carries no entity for the text, so the carrier set is the only hold.
    first = [*HEAD, BAD_TEXT]
    fixed = [*HEAD, entry("OPEN NOW", "identity", TEXT, depends_on=NO_ENTITY), DOOR]
    result = planned(provider, first, fixed)
    assert not trusted(result.ledger)
    assert "planner_repair_changed_text" in diagnostic_codes(result)
    assert result.ledger.unbound_text_items == 1


@PROVIDER_IDS
def test_r1_1_the_clean_first_reply_adds_no_count(provider: str) -> None:
    clean = [*HEAD, entry("OPEN NOW", "identity", TEXT, depends_on=NO_ENTITY)]
    result = planned(provider, clean, [*clean, DOOR])
    assert trusted(result.ledger) and result.ledger.unbound_text_items == 0
    assert plan(SIGN, result.ledger).status == "expectations"


# The text of "ABIERTO" is not in the prompt "hat OPEN": the model's translation does not bind.
UNBOUND_MERGED = item("ABIERTO", "identity", change_kind=TEXT, depends_on=NO_ENTITY)


@RUNNERS
def test_r1_1_a_merged_repair_that_drops_an_unbound_text_still_reads_unverified(
    runner: Runner,
) -> None:
    first = reply(UNBOUND_MERGED, item("OPEN", "entity"), item("hat", "entity"), authored=False)
    route = route_for(runner, first, reply(item("OPEN", "entity"), item("hat", "entity")))
    outcome = run(runner(route, MERGED_PROMPT))
    assert outcome.failure is None and outcome.ledger_trusted and len(route.calls) == 2
    assert outcome.ledger.unbound_text_items == 1
    assert plan(MERGED_PROMPT, outcome.ledger).problems == ("text_planner_unbound",)


@RUNNERS
def test_r1_1_a_merged_repair_that_keeps_the_unbound_text_stays_refused(runner: Runner) -> None:
    first = reply(UNBOUND_MERGED, item("OPEN", "entity"), *CONFLICT, authored=False)
    second = reply(UNBOUND_MERGED, item("OPEN", "entity"), item("hat", "entity"), authored=False)
    outcome = run(runner(route_for(runner, first, second), MERGED_PROMPT))
    # The merged plan stays refused (binding_unbound in every attempt), so the job falls back to
    # the planner route: no trusted merged ledger and no requirement from the merged reply.
    assert not outcome.ledger_trusted and outcome.ledger.requirements == ()
    assert outcome.ledger.unbound_text_items == 1
    assert all(
        any(row.code == "binding_unbound" for row in attempt.detail.issues)
        for attempt in outcome.attempts
        if attempt.detail is not None
    )


@RUNNERS
def test_r1_1_a_clean_merged_first_reply_adds_no_count(runner: Runner) -> None:
    route = route_for(runner, reply(text_item("OPEN"), item("hat", "entity")))
    outcome = run(runner(route, MERGED_PROMPT))
    assert outcome.ledger_trusted and outcome.ledger.unbound_text_items == 0
    assert len(route.calls) == 1


def test_fix1_repair_dropping_unbound_text_retains_unbound_count_and_reviews() -> None:
    bound = entry("OPEN NOW", "identity", TEXT, depends_on=NO_ENTITY)
    first = [*HEAD, bound, entry("LATE", "identity", TEXT, depends_on=NO_ENTITY)]
    # Reusing the omitted row for a duplicate bound carrier cannot account for LATE.
    outcome = planned("qwen", first, [*HEAD, bound, bound, DOOR])
    assert trusted(outcome.ledger) and outcome.ledger.unbound_text_items == 1
    assert plan(SIGN, outcome.ledger).problems == ("text_planner_unbound",)


@RUNNERS
def test_fix1_merged_vlm_repair_carries_unbound_text(runner: Runner) -> None:
    route = route_for(
        runner,
        reply(UNBOUND_MERGED, *CONFLICT, authored=False),
        reply(text_item("OPEN"), item("hat", "entity")),
    )
    outcome = run(runner(route, MERGED_PROMPT))
    assert outcome.failure == REPAIR_CHANGED_TEXT
    assert not outcome.ledger_trusted and outcome.ledger.unbound_text_items == 1
    assert len(route.calls) == 2


@pytest.mark.parametrize("malformed", [False, True], ids=["bound-parser", "schema-refusal"])
def test_fix1_repair_lineage_second_repair_preserves_baseline(malformed: bool) -> None:
    original = env(SIGN)
    exit_text = stray("EXIT", "identity", TEXT, depends_on=NO_ENTITY)
    enter_text = stray("ENTER", "identity", TEXT, depends_on=NO_ENTITY)
    first_content = json.dumps(reply_json([exit_text], complete=False))
    intermediate = reply_json([enter_text], complete=False)
    if malformed:
        del intermediate["requirements"][0]["kind"]
    intermediate_content = json.dumps(intermediate)
    first = _reply_text_carriers(
        original,
        first_content,
        max_response_bytes=len(first_content.encode("utf-8")),
        wire_revision="v15",
    )
    second = _reply_text_carriers(
        original,
        intermediate_content,
        max_response_bytes=len(intermediate_content.encode("utf-8")),
        wire_revision="v15",
    )
    assert first is not None and second is not None
    clean = [*HEAD, SIGN_ENTITY, DOOR]
    repaired = ledger(SIGN, clean)
    assert carry_unbound_text(repaired, first).unbound_text_items == 1
    carried = carry_unbound_text(repaired, first.include(second).include(first))
    assert trusted(carried) and carried.unbound_text_items == 2
    assert plan(SIGN, carried).problems == ("text_planner_unbound",)
    assert repaired.unbound_text_items == 0


@pytest.mark.parametrize("key", ["excerpt", "segment", "kind", "extra"])
@pytest.mark.parametrize("route_kind", ["claude", "qwen", "per_request", "arm"])
def test_fix1_a_malformed_text_declaration_survives_strict_parse_and_repair(
    route_kind: str, key: str
) -> None:
    def malformed(body: dict[str, Any]) -> str:
        row = body["requirements"][-1]
        if key == "kind":
            del row[key]
        else:
            row[key] = {"excerpt": None, "segment": "zero", "extra": True}[key]
        return json.dumps(body)

    if route_kind in PROVIDERS:
        first = reply_json([*HEAD, SIGN_ENTITY, BAD_TEXT], complete=False)
        second = reply_json([*HEAD, SIGN_ENTITY, DOOR])
        scripted = PROVIDERS[route_kind]([malformed(first), json.dumps(second)])
        service = planner_service(scripted, repair=1 if route_kind == "claude" else 0)
        work = invocation(raw=SIGN, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
        result = asyncio.run(service.plan(work))
        repaired = result.ledger
        attempts = repaired.planner_attempts
        prompt = SIGN
    else:
        runner = arm if route_kind == "arm" else per_request
        valid = reply(item("hat", "entity"), UNBOUND_MERGED, authored=False)

        def first_reply(call: Any) -> str:
            raw = json.loads(valid(call))
            raw["plan"] = json.loads(malformed(raw["plan"]))
            return json.dumps(raw)

        route = route_for(runner, first_reply, reply(item("hat", "entity")))
        outcome = run(runner(route, MERGED_PROMPT))
        if key == "kind":
            assert outcome.failure == "planner_repair_skipped_undeclared_negative"
            assert len(route.calls) == 1
        else:
            assert outcome.failure is None and len(route.calls) == 2
        repaired = outcome.ledger
        attempts = outcome.attempts
        prompt = MERGED_PROMPT
    if key == "kind":
        assert not trusted(repaired)
        assert [item.attempt.value for item in attempts].count("repair") == 0
        assert attempts[-1].repair_skip_reason == "planner_repair_skipped_undeclared_negative"
        return
    assert attempts[-2].outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
    assert trusted(repaired) and repaired.unbound_text_items == 1
    assert plan(prompt, repaired).problems == ("text_planner_unbound",)


@pytest.mark.parametrize("quote", ["café", "CAF\u200bÉ"])
@pytest.mark.parametrize("kind", ["identity", "negative"])
def test_fix1_dropped_text_keeps_spelling_and_polarity_refusals(quote: str, kind: str) -> None:
    prompt = 'Two posters reading "CAFÉ" without a third sign'
    non_text = entry("Two posters", "entity")
    flagged = {"requested_edit": True} if kind == "negative" else {}
    declared = entry(quote, kind, TEXT, depends_on=NO_ENTITY, **flagged)
    first = text_baseline(env(prompt), payload([non_text, declared], prompt=prompt))
    repaired = carry_unbound_text(ledger(prompt, [non_text]), first)
    assert repaired.unbound_text_items == 1
    assert plan(prompt, repaired).problems == ("text_planner_unbound",)


def test_fix1_a_bound_nfc_equivalent_carrier_is_a_trusted_repair() -> None:
    prompt = 'Store with "CAFÉ" banner'
    text = "CAFÉ"
    first = [entry(unicodedata.normalize("NFD", text), "identity", TEXT, depends_on=NO_ENTITY)]
    second = [entry(text, "identity", TEXT, depends_on=NO_ENTITY)]
    scripted = PROVIDERS["qwen"](
        [
            json.dumps(reply_json(first, prompt, complete=False)),
            json.dumps(reply_json(second, prompt)),
        ]
    )
    work = invocation(raw=prompt, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    result = asyncio.run(planner_service(scripted).plan(work))
    assert len(result.ledger.planner_attempts) == 2
    assert trusted(result.ledger) and result.ledger.unbound_text_items == 0
    assert plan(prompt, result.ledger).status == "expectations"


def test_fix1_repair_adds_missing_dependency_metadata_to_bound_text() -> None:
    repaired = reply_json([*HEAD, OPEN_NOW, DOOR])
    first = reply_json([*HEAD, OPEN_NOW, DOOR], complete=False)
    del first["requirements"][len(HEAD)]["depends_on"]
    scripted = PROVIDERS["qwen"]([json.dumps(first), json.dumps(repaired)])
    work = invocation(raw=SIGN, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    result = asyncio.run(planner_service(scripted).plan(work))
    assert len(result.ledger.planner_attempts) == 2
    assert trusted(result.ledger) and result.ledger.unbound_text_items == 0
    assert plan(SIGN, result.ledger).status == "expectations"


def test_fix1_repair_dropping_text_with_an_unbound_dependency_keeps_the_count() -> None:
    text = entry("OPEN NOW", "identity", TEXT, depends_on=(len(HEAD) + 2,))
    first = [*HEAD, text, DOOR, stray("the window", "entity")]
    result = planned("qwen", first, [*HEAD, DOOR])
    assert len(result.ledger.planner_attempts) == 2
    assert trusted(result.ledger) and result.ledger.unbound_text_items == 1
    assert plan(SIGN, result.ledger).problems == ("text_planner_unbound",)


@given(st.lists(st.text(alphabet="XYZ", min_size=1, max_size=8), min_size=1, max_size=7))
def test_fix1_property_permutations_and_drops_keep_every_unbound_declaration(
    quotes: list[str],
) -> None:
    prompt = 'A sign reading "OPEN"'
    original = env(prompt)
    present = entry("OPEN", "identity", TEXT, depends_on=NO_ENTITY)
    first_items = [
        present,
        *(entry(quote, "identity", TEXT, depends_on=NO_ENTITY) for quote in quotes),
    ]
    first = text_baseline(original, payload(first_items, prompt=prompt))
    assert first is not None
    reordered = text_baseline(original, payload(list(reversed(first_items)), prompt=prompt))
    assert reordered == first
    repaired = ledger(prompt, [present])
    assert plan(prompt, repaired).status == "expectations"
    carried = carry_unbound_text(repaired, first.include(reordered))
    assert carried.unbound_text_items == len(quotes)
    assert plan(prompt, carried).problems == ("text_planner_unbound",)


# --- R1-2: a text tag on any kind but a plain negative is counted when it does not bind -----------

CAFE_PROMPT = 'Biển hiệu ghi "CÀ PHÊ"'


def edges(kind: str) -> dict[str, Any]:
    """The explicit empty entity list a dependent kind states (no participant, no default)."""

    return {"depends_on": NO_ENTITY} if RequirementKind(kind) in _DEPENDENT_KINDS else {}


@pytest.mark.parametrize(
    "kind", ["entity", "attribute", "count", "relation", "event", "global", "identity"]
)
def test_r1_2_a_translated_text_on_any_kind_refuses_the_reply(kind: str) -> None:
    value = ledger(
        CAFE_PROMPT,
        [entry("Biển hiệu", "entity"), stray("COFFEE", kind, TEXT, **edges(kind))],
    )
    assert value.status is LedgerStatus.NEEDS_REVIEW and value.requirements == ()
    assert [found.code for found in value.diagnostics] == ["planner_binding_unbound"]
    assert value.unbound_text_items == 1
    assert plan(CAFE_PROMPT, value).status == "planner_unavailable"


@pytest.mark.parametrize("kind", ["entity", "attribute", "count", "relation", "event", "global"])
def test_r1_2_the_same_kind_with_a_verbatim_excerpt_is_a_kind_problem_not_a_count(
    kind: str,
) -> None:
    value = ledger(
        CAFE_PROMPT, [entry("Biển hiệu", "entity"), entry("CÀ PHÊ", kind, TEXT, **edges(kind))]
    )
    assert value.unbound_text_items == 0
    assert plan(CAFE_PROMPT, value).problems == ("text_carrier_kind_invalid",)


def test_r1_2_a_plain_negative_with_an_unbound_text_tag_is_refused_like_any_unbound_item() -> None:
    value = ledger(
        CAFE_PROMPT,
        [entry("Biển hiệu", "entity"), stray("COFFEE", "negative", TEXT, depends_on=NO_ENTITY)],
    )
    assert value.status is LedgerStatus.NEEDS_REVIEW and value.requirements == ()
    assert [found.code for found in value.diagnostics] == ["planner_binding_unbound"]
    assert value.unbound_text_items == 0


def test_r1_2_a_text_tag_on_a_conflicting_duplicate_refuses_the_reply() -> None:
    value = ledger(
        CAFE_PROMPT,
        [
            entry("Biển hiệu", "entity"),
            entry("CÀ PHÊ", "attribute", "style", depends_on=NO_ENTITY),
            entry("CÀ PHÊ", "attribute", TEXT, depends_on=NO_ENTITY),
        ],
    )
    assert value.status is LedgerStatus.NEEDS_REVIEW and value.requirements == ()
    assert "planner_binding_duplicate_conflict" in {found.code for found in value.diagnostics}
    assert value.unbound_text_items == 1


# --- R1-3: place an excerpt before calling it ambiguous


@pytest.mark.parametrize(
    ("prompt", "items", "text"),
    [
        (
            'A small cafe with a neon sign reading "CAFE".',
            [
                entry("A small cafe", "entity"),
                entry("a neon sign", "entity"),
                entry("reading", "event", depends_on=NO_ENTITY),
                entry("CAFE", "identity", TEXT, depends_on=NO_ENTITY),
            ],
            "CAFE",
        ),
        (
            'An open shop with a sign "OPEN" on the door.',
            [
                entry("An open shop", "entity"),
                entry("a sign", "entity"),
                entry("OPEN", "identity", TEXT, depends_on=NO_ENTITY),
                entry("on the door", "relation", depends_on=NO_ENTITY),
            ],
            "OPEN",
        ),
        (
            'Quán cà phê có biển "CÀ PHÊ" trước cửa.',
            [
                entry("Quán cà phê", "entity"),
                entry("có biển", "event", depends_on=NO_ENTITY),
                entry("CÀ PHÊ", "identity", TEXT, depends_on=NO_ENTITY),
                entry("trước cửa", "relation", depends_on=NO_ENTITY),
            ],
            "CÀ PHÊ",
        ),
    ],
    ids=["english-cafe", "english-open", "vietnamese"],
)
def test_r1_3_the_exact_case_occurrence_is_the_text_and_the_ledger_stays_trusted(
    prompt: str, items: list[Any], text: str
) -> None:
    value = ledger(prompt, items)
    assert trusted(value) and value.unbound_text_items == 0
    assert "binding_ambiguous" not in codes(prompt, items)
    carrier = next(found for found in value.requirements if found.text == text)
    assert prompt[carrier.source.start : carrier.source.end] == text
    assert prompt[carrier.source.start - 1] == '"'  # the quoted sign, not the plain word
    outcome = plan(prompt, value)
    assert outcome.status == "expectations"
    assert [(found.expectation.kind, found.expectation.text) for found in outcome.expectations] == [
        ("present", text)
    ]


def test_r1_3_a_quote_that_differs_in_case_binds_nothing_and_the_exact_quote_binds_once() -> None:
    prompt = "Open the shop and hang a sign that reads 'open' above it."

    def with_text(excerpt: str) -> list[Any]:
        return [
            entry("Open the shop", "event", depends_on=NO_ENTITY),
            entry("hang a sign", "event", depends_on=NO_ENTITY),
            entry(excerpt, "identity", TEXT, depends_on=NO_ENTITY),
            entry("above it", "relation", depends_on=NO_ENTITY),
        ]

    # Decision 631: the quote is exact NFC text; the old case-folded fallback to the one quoted
    # occurrence is gone, so "OPEN" is refused instead of being placed on 'open'.
    refused = ledger(prompt, with_text("OPEN"))
    assert refused.status is LedgerStatus.NEEDS_REVIEW and refused.requirements == ()
    assert {"excerpt_not_found", "binding_unbound"} <= set(codes(prompt, with_text("OPEN")))
    items = with_text("open")
    value = ledger(prompt, items)
    assert trusted(value) and value.unbound_text_items == 0
    carrier = next(
        found
        for found in value.requirements
        if found.text.lower() == "open" and found.kind is RequirementKind.IDENTITY
    )
    assert prompt[carrier.source.start - 1] == "'"


def test_r1_3_a_present_text_still_ambiguous_refuses_the_whole_reply() -> None:
    prompt = "Write open on the door and open on the window."
    items = [
        entry("Write", "event", depends_on=NO_ENTITY),
        entry("open", "identity", TEXT, depends_on=NO_ENTITY),
        entry("on the door", "relation", depends_on=NO_ENTITY),
        entry("and", "relation", depends_on=NO_ENTITY),
        entry("on the window", "relation", depends_on=NO_ENTITY),
    ]
    value = tight_ledger(prompt, items)
    assert value.unbound_text_items == 1
    assert not trusted(value) and value.requirements == ()
    assert "binding_ambiguous" in codes(prompt, items)
    assert [found.code for found in value.diagnostics] == ["planner_binding_ambiguous"]
    assert plan(prompt, value).status == "planner_unavailable"


def test_r1_3_an_absent_text_still_ambiguous_leaves_the_ledger_untrusted() -> None:
    prompt = "Remove open from the door and keep open on the window."
    items = [
        entry("Remove", "event", depends_on=NO_ENTITY),
        entry(
            "open",
            "negative",
            TEXT,
            requested_edit=True,
            depends_on=NO_ENTITY,
            negative_target="text",
        ),
        entry("from the door", "relation", depends_on=NO_ENTITY),
        entry("keep", "event", depends_on=NO_ENTITY),
        entry("on the window", "relation", depends_on=NO_ENTITY),
    ]
    found = codes(prompt, items)
    assert {"binding_ambiguous", "text_unbound"} <= set(found)
    assert "binding_ambiguous" in BLOCKING_PLANNER_ISSUES
    value = ledger(prompt, items)
    assert not trusted(value) and value.unbound_text_items == 1
    assert not any(
        found.kind is RequirementKind.NEGATIVE and found.requested_edit
        for found in value.requirements
    )
    assert plan(prompt, value).status == "planner_unavailable"


def test_r1_3_an_absent_text_with_one_exact_case_occurrence_is_placed_there() -> None:
    prompt = 'Remove the word "OPEN" from the sign, the open shop stays.'
    items = [
        entry("Remove", "event", depends_on=NO_ENTITY),
        entry("the word", "entity"),
        entry(
            "OPEN",
            "negative",
            TEXT,
            requested_edit=True,
            depends_on=NO_ENTITY,
            negative_target="text",
        ),
        entry("from the sign", "relation", depends_on=NO_ENTITY),
        entry("the open shop", "entity"),
        entry("stays", "event", depends_on=NO_ENTITY),
    ]
    value = ledger(prompt, items)
    assert trusted(value)
    flagged = next(found for found in value.requirements if found.requested_edit)
    assert flagged.source.start == prompt.index('"OPEN"')
    assert flagged.source.excerpt == '"OPEN"'
    assert plan(prompt, value).texts == (TextExpectation("absent", "OPEN"),)


def test_r1_3_two_exact_case_unquoted_occurrences_stay_ambiguous_and_never_pick_the_first() -> None:
    prompt = "Write open on the door and open on the window."
    bound, issues = resolve_planner_payload(
        env(prompt),
        payload([entry("open", "identity", TEXT, depends_on=NO_ENTITY)]),
    )
    assert not [found for found in bound if found.kind is RequirementKind.IDENTITY]
    assert {issue.code for issue in issues} >= {"binding_ambiguous"}


# --- T-E2d fix 3: a skipped ambiguous text is a skip in every later pass

AMBIGUOUS_CAFE = "Sign reading cafe beside a cafe wall"


def cafe_items(*extra: Any) -> list[Any]:
    return [
        entry("Sign", "entity"),
        entry("reading", "event", depends_on=[0]),
        entry("beside", "relation", depends_on=[0, 3]),
        entry("a cafe wall", "entity"),
        *extra,
    ]


@pytest.mark.parametrize("depends_on", [None, [0]])
def test_fix3_an_ambiguous_present_text_with_or_without_depends_on_refuses_the_reply(
    depends_on: list[int] | None,
) -> None:
    stated = NO_ENTITY if depends_on is None else tuple(depends_on)
    items = cafe_items(entry("cafe", "identity", TEXT, depends_on=stated))
    value = tight_ledger(AMBIGUOUS_CAFE, items)
    assert value.unbound_text_items == 1
    assert not trusted(value) and value.requirements == ()
    assert [found.code for found in value.diagnostics] == ["planner_binding_ambiguous"]
    assert "binding_unbound" not in codes(AMBIGUOUS_CAFE, items)
    assert plan(AMBIGUOUS_CAFE, value).status == "planner_unavailable"


def test_fix3_an_ambiguous_text_is_refused_the_same_with_or_without_a_dependency() -> None:
    with_dependency = tight_ledger(
        AMBIGUOUS_CAFE, cafe_items(entry("cafe", "identity", TEXT, depends_on=[0]))
    )
    without = tight_ledger(
        AMBIGUOUS_CAFE, cafe_items(entry("cafe", "identity", TEXT, depends_on=NO_ENTITY))
    )
    assert with_dependency.requirements == without.requirements == ()
    assert with_dependency.coverage_verdict == without.coverage_verdict
    assert with_dependency.diagnostics == without.diagnostics


def test_fix3_no_item_can_point_at_a_text_so_no_binding_target_is_ever_skipped() -> None:
    # A target must be an entity and a text is an identity or a negative: the payload is refused
    # before the resolver runs, so "a dependency on a skipped item" cannot reach the later passes.
    with pytest.raises(ValidationError, match="binding target must be an entity"):
        payload(
            [
                entry("Sign", "entity"),
                entry("cafe", "identity", TEXT, depends_on=NO_ENTITY),
                entry("beside", "relation", depends_on=[0, 1]),
            ]
        )


def test_fix3_an_ambiguous_absent_text_with_depends_on_still_blocks() -> None:
    prompt = "Remove cafe from the sign beside a cafe wall"
    items = [
        entry("the sign", "entity"),
        entry("Remove", "event", depends_on=[0]),
        entry("beside", "relation", depends_on=[0, 3]),
        entry("a cafe wall", "entity"),
        entry("cafe", "negative", TEXT, requested_edit=True, depends_on=[0]),
    ]
    found = codes(prompt, items)
    assert {"binding_ambiguous", "text_unbound"} <= set(found)
    value = tight_ledger(prompt, items)
    assert not trusted(value) and value.unbound_text_items == 1
    assert not any(found.requested_edit for found in value.requirements)
    assert plan(prompt, value).status == "planner_unavailable"


def test_fix3_an_entity_inside_a_text_is_the_models_declaration_and_an_ambiguous_one_refuses() -> (
    None
):
    # tasks/archive/closed-20261231/R3_AUDIT_FIX_A2_TASK.md:167-169, decision 630: the model
    # declares entity and identity.
    prompt = "Sign reading Cafe Roma beside a Cafe Roma wall"
    items = [
        entry("Sign", "entity"),
        entry("Cafe", "entity"),
        entry("Cafe Roma", "identity", TEXT, depends_on=NO_ENTITY),
        entry("a Cafe Roma wall", "entity"),
    ]
    # Repeated exact quotes remain ambiguous. The unique sibling binds both declarations.
    assert "binding_ambiguous" in codes(prompt, items)
    assert not trusted(ledger(prompt, items))
    unique = "Sign reading Cafe Roma beside a wall"
    unique_items = [
        entry("Sign", "entity"),
        entry("Cafe", "entity"),
        entry("Cafe Roma", "identity", TEXT, depends_on=NO_ENTITY),
        entry("a wall", "entity"),
    ]
    assert "binding_entity_in_identity" not in codes(unique, unique_items)
    assert codes(unique, unique_items) == []


# --- R1-4: strict judging is bounded in time


def read(*lines: str) -> ReaderReading:
    return ReaderReading("r1", "0" * 64, tuple(lines), True, False, 0)


def judged(expectations: list[TextExpectation], lines: list[str], mode: str) -> Any:
    return judge_text(tuple(expectations), [read(*lines)], mode=mode, min_agreeing_readers=1)


@pytest.mark.parametrize("mode", ["strict", "lenient"])
@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_r1_4_800_blank_lines_and_a_text_finish_in_well_under_a_second(
    mode: str, blank: str
) -> None:
    started = time.perf_counter()
    result = judged([TextExpectation("present", "HELLO")], [blank] * 800 + ["HELLO"], mode)
    elapsed = time.perf_counter() - started
    assert result.status == "matched"
    assert elapsed < 1.0, f"{mode} judging took {elapsed:.2f}s"


@pytest.mark.parametrize("mode", ["strict", "lenient"])
def test_r1_4_many_blank_and_short_lines_stay_linear(mode: str) -> None:
    started = time.perf_counter()
    lines = ["A", ""] * 2000
    present = judged([TextExpectation("present", "A B C D")], lines, mode)
    absent = judged([TextExpectation("absent", "HELLO")], ["\n"] * 3000 + ["HELLO"], mode)
    assert time.perf_counter() - started < 2.0
    # The reading holds only "A" lines, so "A B C D" is missing in both modes (it was an
    # always-true assertion before): the point is that the verdict is reached in linear time.
    assert present.status == "mismatch"
    assert absent.status == "mismatch"


@pytest.mark.parametrize(
    ("text", "status"),
    [
        (" HELLO", "mismatch"),  # leading whitespace, found after the blank lines
        ("\tHELLO", "mismatch"),
        (" HELX", "matched"),  # leading whitespace, never found: every run start fails once
        ("HELLO ", "mismatch"),
        (" HELLO ", "mismatch"),
        ("HELLO  WORLD", "matched"),
    ],
)
@pytest.mark.parametrize("blank", ["", " "])
def test_r1_4_an_absent_text_with_edge_whitespace_over_thousands_of_blank_lines_is_fast(
    text: str, status: str, blank: str
) -> None:
    # The old search needed 2 s for 32000 blank lines (quadratic); the new one takes milliseconds.
    lines = [blank] * 40000 + ["HELLO", blank]
    started = time.perf_counter()
    result = judged([TextExpectation("absent", text)], lines, "strict")
    elapsed = time.perf_counter() - started
    assert result.status == status
    assert elapsed < 1.0, f"strict absent search took {elapsed:.2f}s"


def old_occurrences(expected: str, joined: str) -> list[tuple[int, int]]:
    """The attempt-1 search: a greedy whitespace run, every start position (quadratic)."""

    pattern = re.compile(
        "".join(
            r"\s+" if part.isspace() else re.escape(part) for part in re.split(r"(\s+)", expected)
        )
    )
    found = []
    match = pattern.search(joined)
    while match is not None:
        found.append((match.start(), match.end()))
        match = pattern.search(joined, match.start() + 1)
    return found


@settings(max_examples=300, deadline=None)
@given(
    expected=st.sampled_from(["A", " A", "A ", " A ", "A B", "A  B", " A B ", "AB", "\nA", "A\n"]),
    pieces=st.lists(st.sampled_from(["A", "B", "AB", " ", "\n", "  ", "\t"]), max_size=9),
)
def test_r1_4_the_run_bounded_occurrences_keep_the_old_verdict(
    expected: str, pieces: list[str]
) -> None:
    from image_correction.text_check import _occurrences

    joined = "".join(pieces)
    old = old_occurrences(expected, joined)
    new = _occurrences(expected, joined, "strict")
    assert bool(old) == bool(new)
    # Every old occurrence lies inside a kept one, so any excuse covers both or neither.
    assert all(any(a <= s and e <= b for a, b in new) for s, e in old)
    for a, b in new:
        assert re.fullmatch(
            "".join(
                r"\s+" if part.isspace() else re.escape(part)
                for part in re.split(r"(\s+)", expected)
            ),
            joined[a:b],
        )


def test_r1_4_blank_lines_between_words_do_not_join_a_strict_run() -> None:
    assert judged(
        [TextExpectation("present", "HELLO WORLD")], ["HELLO", "WORLD"], "strict"
    ).verified
    assert not judged(
        [TextExpectation("present", "HELLO WORLD")], ["HELLO", "", "WORLD"], "strict"
    ).verified
    assert judged(
        [TextExpectation("present", "HELLOWORLD")], ["HELLO", "", "WORLD"], "lenient"
    ).verified


WORDS = ["A", "AB", "B", "HELLO", "", " ", "x y"]


def brute(expected: str, keys: list[str], mode: str) -> bool:
    from image_correction.text_check import _run_matches

    return any(
        _run_matches(expected, keys[start : end + 1], mode)
        for start in range(len(keys))
        for end in range(start, len(keys))
        if keys[start] and keys[end]
    )


@settings(max_examples=120, deadline=None)
@given(
    expected=st.sampled_from(["A", "A B", "AB", "A AB", "HELLO", "x y", "HELLO A B", "AB B"]),
    lines=st.lists(st.sampled_from(WORDS), max_size=7),
    mode=st.sampled_from(["strict", "lenient"]),
)
def test_r1_4_the_bounded_search_finds_what_the_exhaustive_search_finds(
    expected: str, lines: list[str], mode: str
) -> None:
    from image_correction.text_check import _keys, _run_spans

    keys = _keys(lines, mode)
    wanted = expected if mode == "strict" else "".join(expected.split()).lower()
    assert bool(_run_spans(wanted, keys, mode)) == brute(wanted, keys, mode)


# --- R1-6: the two surviving mutants


@pytest.mark.parametrize("mode", ["strict", "lenient"])
def test_r1_6a_a_longer_absent_text_is_not_excused_by_a_shorter_present_run(mode: str) -> None:
    # "OPEN NOW" must be gone and "OPEN" must show; the reader sees OPEN NOW over two lines.
    expectations = [TextExpectation("absent", "OPEN NOW"), TextExpectation("present", "OPEN")]
    result = judged(expectations, ["OPEN", "NOW"], mode)
    assert result.status == "mismatch" and "text_unexpected" in result.reason_codes
    gone = judged(expectations, ["OPEN"], mode)
    assert gone.status == "matched"


def test_r1_6b_an_upgraded_ledger_is_untrusted_for_the_text_plan() -> None:
    prompt = 'Biển hiệu ghi "MỞ CỬA"'
    value = ledger(
        prompt,
        [entry("Biển hiệu", "entity"), entry("MỞ CỬA", "identity", TEXT, depends_on=NO_ENTITY)],
    )
    assert plan(prompt, value).status == "expectations"
    upgraded = value.model_copy(update={"upgraded_from_version": "2"})
    outcome = plan(prompt, upgraded)
    assert outcome.planner == "untrusted" and outcome.status == "planner_unavailable"


# --- R1-7: a request text must cut no word


@pytest.mark.parametrize(
    ("prompt", "text"),
    [
        ("The shop REOPENED today", "OPEN"),
        ("Quán PHỞTHỊT mở cửa", "PHỞ"),
        ("The REOPENED shop", "REOPEN"),
    ],
)
def test_r1_7_a_bound_model_quote_is_not_vetoed_by_word_shape(prompt: str, text: str) -> None:
    assert not occurs_on_unit_boundary(prompt, text)
    outcome = plan_text_expectations(ledger=None, prompt=prompt, request_texts=(text,), **LIMITS)
    assert outcome.status == "expectations"
    assert outcome.texts == (TextExpectation("present", text),)


@pytest.mark.parametrize(
    ("prompt", "text"),
    [
        ("The shop REOPENED, sign OPEN today", "OPEN"),
        ('Sign says "OPEN"', "OPEN"),
        ("招牌上写着营业中", "营业中"),
        ("招牌上写着营业中", "营业"),
        ("Phở bò", "Phở"),
    ],
)
def test_r1_7_a_request_text_on_a_word_boundary_somewhere_is_admitted(
    prompt: str, text: str
) -> None:
    assert occurs_on_unit_boundary(prompt, text)
    outcome = plan_text_expectations(ledger=None, prompt=prompt, request_texts=(text,), **LIMITS)
    assert outcome.status == "expectations"


def test_r1_7_the_boundary_check_reads_the_prompt_in_nfc() -> None:
    import unicodedata

    prompt = unicodedata.normalize("NFD", "Quán PHỞ BÒ")
    assert occurs_on_unit_boundary(prompt, unicodedata.normalize("NFC", "PHỞ BÒ"))
    assert not occurs_on_unit_boundary(prompt, "")


# --- R1-8: opposite polarities may contain one another, in either direction


def test_r1_8_an_absent_text_longer_than_the_present_one_is_no_plan_conflict() -> None:
    prompt = 'Remove "OPEN NOW" from the door.\nThe window must read "OPEN".'
    value = ledger(
        prompt,
        [
            entry("Remove", "event", depends_on=NO_ENTITY),
            entry(
                "OPEN NOW",
                "negative",
                TEXT,
                requested_edit=True,
                depends_on=NO_ENTITY,
                negative_target="text",
            ),
            entry("from the door", "relation", depends_on=NO_ENTITY),
            entry("The window must read", "event", segment=1, depends_on=NO_ENTITY),
        ],
    )
    outcome = plan(prompt, value, request_texts=("OPEN",))
    assert outcome.status == "expectations"
    assert [(found.expectation.kind, found.expectation.text) for found in outcome.expectations] == [
        ("absent", "OPEN NOW"),
        ("present", "OPEN"),
    ]
    # ... and the judge does not excuse the longer old text by the shorter new one (test_r1_6a).
    texts = outcome.texts
    assert judged(list(texts), ["OPEN", "NOW"], "strict").status == "mismatch"


# --- Decision 631: distinct NFC literals remain independent obligations


def test_gemini_f02_a_request_and_planner_text_that_differ_in_case_remain_distinct() -> None:
    prompt = 'The sign says "open now".\nThe tag says OPEN NOW.'
    value = ledger(
        prompt,
        [
            entry("The sign says", "event", depends_on=NO_ENTITY),
            entry("open now", "identity", TEXT, depends_on=NO_ENTITY),
            entry("The tag says", "event", segment=1, depends_on=NO_ENTITY),
        ],
        segment=0,
    )
    value = plan(prompt, value, request_texts=("OPEN NOW",))
    assert value.status == "expectations" and len(value.expectations) == 2
    assert {item.expectation.text for item in value.expectations} == {"open now", "OPEN NOW"}
    assert {item.provenance for item in value.expectations} == {"request", "planner"}


def test_gemini_f02_two_planner_spellings_keep_independent_ids() -> None:
    prompt = 'Tag one says "OPEN".\nTag two says "open".'
    first = entry("OPEN", "identity", TEXT, depends_on=NO_ENTITY)
    second = entry("open", "identity", TEXT, segment=1, depends_on=NO_ENTITY)
    value = ledger(prompt, [first, second])
    outcome = plan(prompt, value)
    assert outcome.status == "expectations" and len(outcome.expectations) == 2
    assert all(len(item.requirement_ids) == 1 for item in outcome.expectations)
    assert {item.expectation.text for item in outcome.expectations} == {"OPEN", "open"}


def test_gemini_f02_different_nfc_literals_with_opposite_polarities_are_not_a_conflict() -> None:
    prompt = 'Remove the word "open" from the door.\nThe window says "OPEN".'
    value = ledger(
        prompt,
        [
            entry(
                "open",
                "negative",
                TEXT,
                requested_edit=True,
                depends_on=NO_ENTITY,
                negative_target="text",
            ),
            entry("OPEN", "identity", TEXT, segment=1, depends_on=NO_ENTITY),
        ],
    )
    outcome = plan(prompt, value)
    assert outcome.status == "expectations"
    assert set(outcome.texts) == {
        TextExpectation("absent", "open"),
        TextExpectation("present", "OPEN"),
    }
