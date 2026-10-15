"""R-195: the count grammar reads 1..999 and no user quantity meets a product cap.

Invariants (decision 130, fail-closed allowlist), each a Hypothesis property on the default
derandomized ``ci`` profile:

* every n in 1..999 in every accepted spelling parses to exactly n (ordinals 2..999);
* text outside the allowlist never yields a count: whenever ``trusted_count`` answers, the
  text is one canonical lead + numeral + noun + tail template for that very number;
* the only refusals of an accepted n are feasibility checks or the named protocol bounds.

The pre-mortem classes of ``tasks/R3_QUANTITY_CAPS_PREMORTEM_GEMINI.md`` are tracked below
(class 1 Unicode and spelling, 2 negation and quantity, 3 identity and binding, 4 ordinal
arithmetic, 5 resource exhaustion, 6 protocol and evidence integrity, 7 false-pass paths).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.observation_audit import (
    COUNT_GRAMMAR_MAX,
    MAX_ADDED_INSTANCES,
    MAX_EXISTING_INSTANCES,
    MAX_REPLY_BOXES,
    PlacementCode,
    count_beyond_grammar,
    parse_placement_reply,
    placement_groups,
    placement_schema,
    trusted_count,
)
from tests.unit.number_forms import (
    cardinal_forms,
    digit_ordinal,
    duration_ambiguous,
    ordinal_forms,
    ordinal_words,
)
from tests.unit.test_missing_object_placement import (
    ABSENT,
    LIMITS,
    MISSING,
    SAT,
    add,
    approved,
    cat_case,
    count_case,
    count_ledger,
    count_reply,
    decide,
    make_ledger,
    verdicts,
)

# Test-only copies of the closed leads and tails; the oracle is written apart from the parser.
CARDINAL_LEADS = ("", "exactly ", "only ", "just ", "there are ", "there are exactly ")
CARDINAL_TAILS = ("", " are present", ".")
ORDINAL_LEADS = ("", "a ", "an ", "there is a ")
NOUN = "mug"


def accepted_cardinal_texts(n: int) -> set[str]:
    return {
        f"{lead}{form} mugs{tail}"
        for form in cardinal_forms(n)
        for lead in CARDINAL_LEADS
        for tail in CARDINAL_TAILS
    }


@given(st.integers(1, COUNT_GRAMMAR_MAX), st.data())
def test_every_cardinal_in_every_accepted_form_parses_to_its_value(n: int, data: Any) -> None:
    form = data.draw(st.sampled_from(cardinal_forms(n)))
    lead = data.draw(st.sampled_from(CARDINAL_LEADS))
    tail = data.draw(st.sampled_from(CARDINAL_TAILS))
    assert trusted_count(f"{lead}{form} mugs{tail}", NOUN) == n
    assert trusted_count(f"{form} mug", NOUN) == n
    assert trusted_count(f"{form.upper()} MUGS", NOUN) == n


@given(st.integers(2, COUNT_GRAMMAR_MAX), st.data())
def test_every_ordinal_in_every_accepted_form_parses_to_its_value(n: int, data: Any) -> None:
    form = data.draw(st.sampled_from(ordinal_forms(n)))
    # The article spelling ("a hundredth") already carries its article: no second lead.
    leads = ("",) if form.startswith(("a ", "an ")) else ORDINAL_LEADS
    lead = data.draw(st.sampled_from(leads))
    assert trusted_count(f"{lead}{form} mug", NOUN, ordinal=True) == n
    # An ordinal is never a cardinal count, and a cardinal is never read as an ordinal.
    assert trusted_count(f"{lead}{form} mug", NOUN) is None
    assert trusted_count(f"{cardinal_forms(n)[0]} mugs", NOUN, ordinal=True) is None


VOCABULARY = [
    *["a", "an", "the", "and", "or", "no", "not", "of", "than", "more", "less", "least", "most"],
    *["exactly", "only", "mug", "mugs", "plate", "plates", "one", "two", "three", "ten", "twenty"],
    *["thirty", "forty", "ninety", "hundred", "thousand", "first", "second", "twentieth", "oh"],
    *["eleven", "nineteen", "twenty-one", "ninety-nine", "twenty-first", "1", "7", "21", "100"],
    *["101", "999", "1000", "07", "1st", "2nd", "21st", "112th", "\u00bd", "\uff12", "\u0662"],
]


@given(st.lists(st.sampled_from(VOCABULARY), min_size=1, max_size=9).map(" ".join))
def test_text_outside_the_allowlist_never_yields_a_count(text: str) -> None:
    result = trusted_count(text, NOUN)
    if result is None:
        return
    # Oracle: an answer means the text is exactly one canonical template for that number.
    assert 1 <= result <= COUNT_GRAMMAR_MAX
    singular = {template.replace(" mugs", " mug") for template in accepted_cardinal_texts(result)}
    assert text in accepted_cardinal_texts(result) | singular | _wide_forms(result)


def _wide_forms(n: int) -> set[str]:
    """Fullwidth digits fold into ASCII digits under NFKC (a documented existing allowance)."""

    wide = str(n).translate({ord("0") + i: 0xFF10 + i for i in range(10)})
    return {f"{lead}{wide} {noun}" for lead in CARDINAL_LEADS for noun in ("mug", "mugs") if n < 10}


@given(st.integers(COUNT_GRAMMAR_MAX + 1, 10**7))
def test_a_number_beyond_the_grammar_is_named_and_never_counted(n: int) -> None:
    text = f"{n} mugs"
    assert trusted_count(text, NOUN) is None
    assert count_beyond_grammar(text, NOUN)


@pytest.mark.parametrize(
    "text",
    ["one thousand mugs", "a thousand mugs", "two thousand mugs", "a million mugs", "1000 mugs"],
)
def test_a_magnitude_word_above_the_hundreds_is_beyond_the_grammar(text: str) -> None:
    assert trusted_count(text, NOUN) is None
    assert count_beyond_grammar(text, NOUN)


@pytest.mark.parametrize(
    "text",
    ["twenty mugs", "999 mugs", "five hundred mugs", "mugs", "1,000 mugs", "07 mugs"],
)
def test_beyond_grammar_is_only_a_well_formed_numeral_over_the_limit(text: str) -> None:
    assert not count_beyond_grammar(text, NOUN)


# F6: an ordinal over 999 is named like a cardinal over 999, and still never counted.
@pytest.mark.parametrize(
    "text",
    [
        "a 1000th mug",
        "a 1001st mug",
        "a thousandth mug",
        "a thousand and first mug",
        "a one hundred thousandth mug",
        "a millionth mug",
        "a 99999th mug",
    ],
)
def test_an_ordinal_beyond_the_grammar_is_named_and_never_counted(text: str) -> None:
    assert trusted_count(text, NOUN, ordinal=True) is None
    assert count_beyond_grammar(text, NOUN, ordinal=True)


@pytest.mark.parametrize("text", ["a 999th mug", "a hundredth mug", "a thousandth cup", "a mug"])
def test_an_ordinal_is_beyond_the_grammar_only_when_well_formed_over_the_limit(text: str) -> None:
    assert not count_beyond_grammar(text, NOUN, ordinal=True)


# PM override (decision 278): one contiguous numeral is one number.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("twenty one mugs", 21),
        ("twenty-one mugs", 21),
        ("ninety nine mugs", 99),
        ("a hundred and one mugs", 101),
        ("a hundred one mugs", 101),
        ("one hundred and twenty one mugs", 121),
        ("two hundred and fifty-five mugs", 255),
        ("nine hundred ninety nine mugs", 999),
        ("a hundred and thirty mugs", 130),
        ("there are 21 mugs", 21),
    ],
)
def test_one_contiguous_numeral_is_one_count(text: str, expected: int) -> None:
    assert trusted_count(text, NOUN) == expected


@pytest.mark.parametrize("space", ["\u00a0", "\u2009", "\u202f", "\t"])
def test_unicode_space_folds_to_the_one_space_of_a_compound(space: str) -> None:
    # NFKC folds space-like characters; the existing grammar already reads a no-break space.
    assert trusted_count(f"twenty{space}one mugs", NOUN) == 21


# Class 1: Unicode and spelling; class 2: a second number or a quantity word.
@pytest.mark.parametrize(
    "text",
    [
        "twenty mugs and one plate",
        "five and two mugs",
        "two and twenty mugs",
        "twenty and one mugs",
        "one and one mugs",
        "twenty twenty mugs",
        "twenty one one mugs",
        "one twenty mugs",
        "hundred mugs",
        "a hundred and a hundred mugs",
        "a hundred and zero mugs",
        "a hundred and 5 mugs",
        "5 5 mugs",
        "seven oh seven mugs",
        "twenty\u2010one mugs",
        "twenty\u2013one mugs",
        "twenty\u2014one mugs",
        "twenty\u2011one mugs",
        "twenty\u00adone mugs",
        "twenty\u2212one mugs",
        "twenty\uff0done mugs",
        "twenty\u200bone mugs",
        "\u0662\u0661 mugs",
        "\u00b2\u00b9 mugs",
        "2\u00b2 mugs",
        "\u00bd mug",
        "007 mugs",
        "07 mugs",
        "1,000 mugs",
        "1.000 mugs",
        "1_000 mugs",
        "21.5 mugs",
        "2e1 mugs",
        "0x15 mugs",
        "0 mugs",
        "zero mugs",
        "-5 mugs",
        "+5 mugs",
        "5-6 mugs",
        "twenty- one mugs",
        "twenty -one mugs",
        "twenty--one mugs",
        "-twenty-one mugs",
        "twenty-one- mugs",
        "forty-ten mugs",
        "twenty-twenty mugs",
        "ten-one mugs",
        "hundred-one mugs",
        "one-hundred mugs",
    ],
)
def test_malformed_or_foreign_numerals_never_establish_a_count(text: str) -> None:
    assert trusted_count(text, NOUN) is None


@pytest.mark.parametrize(
    "text",
    [
        "not twenty one mugs",
        "not exactly 21 mugs",
        "no more than 21 mugs",
        "at least twenty mugs",
        "at most twenty mugs",
        "more than twenty mugs",
        "fewer than twenty mugs",
        "twenty mugs or more",
        "twenty mugs or fewer",
        "twenty or more mugs",
        "twenty or thirty mugs",
        "twenty to thirty mugs",
        "twenty-five to thirty mugs",
        "about twenty mugs",
        "around twenty mugs",
        "approximately 21 mugs",
        "over twenty mugs",
        "under twenty mugs",
        "twenty mugs each",
        "each of twenty mugs",
        "twenty pairs of mugs",
        "twenty dozen mugs",
        "a dozen mugs",
        "twenty mugs, no mugs",
        "twenty red mugs",
        "twenty large mugs on the table",
        "twenty mugs and plates",
        "twenty",
        "mugs",
        "",
        " ",
    ],
)
def test_negation_range_and_quantity_modifiers_never_establish_a_count(text: str) -> None:
    assert trusted_count(text, NOUN) is None


@pytest.mark.parametrize(
    "text",
    [
        "twenty cups",
        "twenty plates",
        "twenty mugs and one plate",
        "twenty mugs of coffee",
        "twenty mugs on twenty plates",
        "twenty coffee mugs",
    ],
)
def test_a_count_of_another_noun_never_binds_to_the_target(text: str) -> None:
    # Class 3: the number belongs to the noun the text names, not to the model's target.
    assert trusted_count(text, NOUN) is None


# Class 4: ordinal arithmetic. "the N-th mug" asks for one more mug when N-1 are visible.
@pytest.mark.parametrize(
    "text",
    [
        "the twenty first mug",
        "a 1st mug",
        "a first mug",
        "a 2st mug",
        "a 21th mug",
        "a 11st mug",
        "a 1000th mug",
        "a zeroth mug",
        "a twenty-oneth mug",
        "a twentyfirst mug",
        "a second and third mug",
        "a second mug and a third mug",
        "a twenty first and a second mug",
        "a second twenty mug",
        "a second",
        "every second mug",
        "the second mug",
    ],
)
def test_ordinal_arithmetic_attacks_are_not_counted(text: str) -> None:
    assert trusted_count(text, NOUN, ordinal=True) is None


@pytest.mark.parametrize(
    "text",
    [
        "a \uff53\uff45\uff43\uff4f\uff4e\uff44 mug",
        "a \uff12nd mug",
        "a \u017fecond mug",
        "a \ufb01fth mug",
        "a twenty-\ufb01fth mug",
        "a \u017feventh mug",
    ],
)
def test_an_ordinal_is_plain_ascii_in_its_raw_spelling(text: str) -> None:
    # NFKC or casefold would fold these into a valid ordinal; the raw text must already be one.
    assert trusted_count(text, NOUN, ordinal=True) is None


# F3: a hyphenated or spaced unit may be a duration or an era, never an object ordinal.
@pytest.mark.parametrize(
    ("text", "noun"),
    [
        ("a thirty-second timer", "timer"),
        ("a twenty second clip", "clip"),
        ("a ninety-second mug", "mug"),
        ("a hundred and twenty-second mug", "mug"),
        ("a sixty-minute mug", "mug"),
        ("a twenty-first-century mug", "mug"),
        ("a thirty-second-long mug", "mug"),
    ],
)
def test_a_duration_like_unit_is_never_an_ordinal(text: str, noun: str) -> None:
    assert trusted_count(text, noun, ordinal=True) is None
    assert trusted_count(text, noun) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a 32nd timer", 32),
        ("a thirty-first timer", 31),
        ("a thirty-third timer", 33),
        ("a hundred and second timer", 102),
        ("a second timer", 2),
    ],
)
def test_an_ordinal_with_no_duration_reading_is_still_counted(text: str, expected: int) -> None:
    assert trusted_count(text, "timer", ordinal=True) == expected


# Drawn directly: filtering the full range keeps about one number in eight and trips
# Hypothesis' filter_too_much health check (the check stays on).
DURATION_AMBIGUOUS_COUNTS = [n for n in range(2, COUNT_GRAMMAR_MAX + 1) if duration_ambiguous(n)]


@given(st.sampled_from(DURATION_AMBIGUOUS_COUNTS), st.booleans())
def test_a_tens_second_ordinal_in_words_is_never_counted(n: int, hyphen: bool) -> None:
    words = ordinal_words(n, hyphen=hyphen)
    assert trusted_count(f"a {words} mug", NOUN, ordinal=True) is None
    assert trusted_count(f"a {digit_ordinal(n)} mug", NOUN, ordinal=True) == n


def test_the_ordinal_total_is_the_ordinal_and_adds_exactly_one() -> None:
    assert trusted_count("a twenty first mug", NOUN, ordinal=True) == 21
    assert trusted_count("a twenty-first mug", NOUN, ordinal=True) == 21
    assert trusted_count("a hundred and first mug", NOUN, ordinal=True) == 101
    assert trusted_count("a 112th mug", NOUN, ordinal=True) == 112


# Class 5 and the reply bounds: a count is planned under feasibility only; the reply
# protocol alone names its own limit.
def cups_prompt(n: int) -> tuple[str, str]:
    return f"a intact table, {n} cups on the table", f"{n} cups"


def grid(count: int, *, x0: int, y0: int, size: int = 80, columns: int = 7) -> list[list[int]]:
    """Row-major footprints of one size that never overlap each other."""

    boxes = []
    for index in range(count):
        row, column = divmod(index, columns)
        left, top = x0 + column * (size + 5), y0 + row * (size + 5)
        boxes.append([left, top, left + size, top + size])
    return boxes


def new_boxes(count: int) -> list[list[int]]:
    return grid(count, x0=330, y0=480)


def small_grid(count: int) -> list[list[int]]:
    return grid(count, x0=0, y0=0, size=20, columns=20)


def group_plan(ledger: Any, verdict_tuple: Any, proposals: Any) -> Any:
    return placement_groups(
        ledger=ledger, verdicts=verdict_tuple, proposals=proposals, policy=approved(), limits=LIMITS
    )


@given(st.integers(1, COUNT_GRAMMAR_MAX))
def test_an_accepted_count_is_only_ever_refused_by_a_named_bound(n: int) -> None:
    prompt, count = cups_prompt(n)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    room = MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES
    if n > room:
        # The total cannot fit any reply: grouping names the bound and both numbers.
        plan = group_plan(ledger, verdict_tuple, proposals)
        assert not plan.groups
        assert set(plan.failures.values()) == {PlacementCode.REPLY_BOUNDS}
        assert set(plan.details.values()) == {
            f"{n} requested; one reply carries at most {room} boxes in total"
        }
        return
    outcome = decide(
        ledger, verdict_tuple, proposals, count_reply(required_total=n, new_boxes=new_boxes(1))
    )
    codes = outcome.review_reason_codes()
    if n == 2:
        assert codes == ()
    elif n - 1 > MAX_ADDED_INSTANCES:
        assert codes == (PlacementCode.REPLY_BOUNDS.value,)
        assert outcome.detail_for(1) == (
            f"{n - 1} to add; one reply carries at most {MAX_ADDED_INSTANCES} new boxes"
        )
    else:
        # Too few boxes for the total (or nothing missing at n = 1) is an inconsistent
        # reply, never a cap: the grammar, the total and the bounds are fine for this n.
        assert codes == (PlacementCode.COUNT_INCONSISTENT.value,)


@pytest.mark.parametrize("n", [3, 5, 12, 25])
def test_a_larger_count_is_planned_when_the_reply_shows_room_for_every_object(n: int) -> None:
    prompt, count = cups_prompt(n)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = count_reply(required_total=n, new_boxes=new_boxes(n - 1))
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == ()
    (decision,) = outcome.accepted()
    assert len(decision.new_boxes) == n - 1


def test_the_hundred_and_thirty_cups_request_names_the_reply_bound() -> None:
    prompt = "a intact table, a hundred and thirty cups on the table"
    ledger = make_ledger(
        prompt,
        [
            ("entity", "a intact table"),
            ("count", "a hundred and thirty cups"),
            ("relation", "cups on the table"),
        ],
        max_excerpt_units=6,
    )
    ledger, verdict_tuple, proposals = count_case(ledger)
    plan = group_plan(ledger, verdict_tuple, proposals)
    assert set(plan.failures.values()) == {PlacementCode.REPLY_BOUNDS}
    assert set(plan.details.values()) == {
        "130 requested; one reply carries at most 128 boxes in total"
    }


def test_the_largest_count_a_reply_can_carry_is_planned() -> None:
    n = MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES
    prompt, count = cups_prompt(n)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    visible = grid(MAX_EXISTING_INSTANCES, x0=0, y0=0, size=50, columns=8)
    reply = count_reply(
        required_total=n,
        existing_boxes=visible,
        visible_count=len(visible),
        new_boxes=grid(MAX_ADDED_INSTANCES, x0=0, y0=520, size=50, columns=8),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert PlacementCode.REPLY_BOUNDS.value not in outcome.review_reason_codes()
    assert outcome.review_reason_codes() == ()


def tiny_boxes(count: int) -> list[list[int]]:
    """Parse-only boxes: the parser bounds the list length, not the geometry."""

    return [[0, 0, 1, 1]] * count


def stacked(count: int, *, y0: int) -> list[list[int]]:
    """Non-overlapping 50-unit footprints; 64 of them fill 400 rows, 36 more fit below y0=520."""

    return grid(count, x0=0, y0=y0, size=50, columns=8)


# F1: ``visible_count`` is an observation, so the schema states it up to the grammar bound and
# a count the reply cannot list box by box is a named refusal, never a clamp.
def test_the_reply_schema_states_every_visible_count_the_grammar_reads() -> None:
    ledger, verdict_tuple, proposals = count_case()
    group = group_plan(ledger, verdict_tuple, proposals).groups[0]
    properties = placement_schema(ledger, group, LIMITS)["properties"]
    assert properties["visible_count"]["maximum"] == COUNT_GRAMMAR_MAX
    assert properties["existing_boxes"]["maxItems"] == MAX_EXISTING_INSTANCES
    assert properties["new_boxes"]["maxItems"] == MAX_ADDED_INSTANCES
    # The parser reads up to the grammar bound so that an over-long list gets a named refusal.
    for field in ("existing_boxes", "new_boxes"):
        parse_placement_reply(
            ledger, group, LIMITS, count_reply(**{field: tiny_boxes(COUNT_GRAMMAR_MAX)})
        )
        with pytest.raises(ValidationError):
            parse_placement_reply(
                ledger, group, LIMITS, count_reply(**{field: tiny_boxes(COUNT_GRAMMAR_MAX + 1)})
            )
    parse_placement_reply(ledger, group, LIMITS, count_reply(visible_count=COUNT_GRAMMAR_MAX))
    with pytest.raises(ValidationError):
        parse_placement_reply(
            ledger, group, LIMITS, count_reply(visible_count=COUNT_GRAMMAR_MAX + 1)
        )


@pytest.mark.parametrize("listed", [MAX_EXISTING_INSTANCES, 70])
def test_a_hundred_cups_with_seventy_visible_names_the_reply_bound(listed: int) -> None:
    # A decoder held to 64 boxes states the real count of 70; one that lists all 70 breaks the
    # box bound. Neither may add the 30 (or 36) objects that the clamped count implies.
    prompt, count = cups_prompt(100)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = count_reply(
        required_total=100,
        existing_boxes=stacked(listed, y0=0),
        visible_count=70,
        new_boxes=stacked(30, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.accepted() == ()
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)
    assert outcome.detail_for(1) == "visible_count 70; one reply lists at most 64 existing boxes"


def test_sixty_five_visible_and_listed_cups_is_one_past_the_reply_bound() -> None:
    # Boundary of the box bound: 65 listed and stated is refused, though 65 + 35 = 100.
    prompt, count = cups_prompt(100)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = count_reply(
        required_total=100,
        existing_boxes=stacked(MAX_EXISTING_INSTANCES + 1, y0=0),
        visible_count=MAX_EXISTING_INSTANCES + 1,
        new_boxes=stacked(35, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.accepted() == ()
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)


def test_an_honest_sixty_four_visible_cups_still_add_the_rest() -> None:
    prompt, count = cups_prompt(100)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = count_reply(
        required_total=100,
        existing_boxes=stacked(64, y0=0),
        visible_count=64,
        new_boxes=stacked(36, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == ()
    (decision,) = outcome.accepted()
    assert len(decision.new_boxes) == 36


def test_more_listed_boxes_than_the_reply_bound_is_named_whatever_the_count() -> None:
    prompt, count = cups_prompt(100)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    reply = count_reply(
        required_total=100,
        existing_boxes=stacked(70, y0=0),
        visible_count=MAX_EXISTING_INSTANCES,
        new_boxes=stacked(36, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)
    assert outcome.detail_for(1) == "existing_boxes 70; one reply lists at most 64 existing boxes"


def test_more_new_boxes_than_the_reply_bound_is_named_even_when_few_are_missing() -> None:
    ledger, verdict_tuple, proposals = count_case()
    reply = count_reply(new_boxes=small_grid(MAX_ADDED_INSTANCES + 1))
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    assert outcome.review_reason_codes() == (PlacementCode.REPLY_BOUNDS.value,)
    assert outcome.detail_for(1) == "new_boxes 65; one reply carries at most 64 new boxes"


@settings(deadline=None, max_examples=80)
@given(
    st.integers(2, MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES),
    st.integers(0, COUNT_GRAMMAR_MAX),
    st.integers(0, MAX_ADDED_INSTANCES),
)
def test_for_any_total_and_visible_count_the_outcome_is_exact_or_a_named_refusal(
    n: int, visible: int, added: int
) -> None:
    prompt, count = cups_prompt(n)
    ledger, verdict_tuple, proposals = count_case(count_ledger(prompt, count))
    # A schema-bound decoder lists at most the protocol boxes whatever the true count is.
    reply = count_reply(
        required_total=n,
        existing_boxes=stacked(min(visible, MAX_EXISTING_INSTANCES), y0=0),
        visible_count=visible,
        new_boxes=stacked(added, y0=520),
    )
    outcome = decide(ledger, verdict_tuple, proposals, reply)
    codes = outcome.review_reason_codes()
    accepted = outcome.accepted()
    if accepted:
        # Exact: the objects already visible plus the added ones are the requested total.
        (decision,) = accepted
        assert codes == ()
        assert visible <= MAX_EXISTING_INSTANCES
        assert visible + len(decision.new_boxes) == n
        return
    assert len(codes) == 1
    if visible > MAX_EXISTING_INSTANCES or n - visible > MAX_ADDED_INSTANCES:
        assert codes == (PlacementCode.REPLY_BOUNDS.value,)


# F4: the ordinal room is the 64 listed boxes plus the one object the ordinal adds.
ORDINAL_LIMITS = replace(LIMITS, ordinal_requests=True)


def ordinal_plan(count: str, limits: Any = ORDINAL_LIMITS) -> Any:
    ledger = make_ledger(f"a {count} hat", [("entity", f"a {count} hat")])
    return placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING),
        proposals={0: add("hat")},
        policy=approved(),
        limits=limits,
    )


@pytest.mark.parametrize(
    ("count", "requested"),
    [("sixty-sixth", 66), ("66th", 66), ("hundred and first", 101), ("999th", 999)],
)
def test_an_ordinal_above_the_reply_room_names_the_bound(count: str, requested: int) -> None:
    plan = ordinal_plan(count)
    assert not plan.groups
    assert set(plan.failures.values()) == {PlacementCode.REPLY_BOUNDS}
    assert set(plan.details.values()) == {
        f"{requested} requested; one reply carries at most 65 boxes in total"
    }


def test_the_largest_ordinal_a_reply_can_carry_is_planned() -> None:
    (group,) = ordinal_plan("sixty-fifth").groups
    assert group.ordinal and group.required_total == MAX_EXISTING_INSTANCES + 1


@settings(deadline=None, max_examples=60)
@given(st.integers(2, COUNT_GRAMMAR_MAX))
def test_an_ordinal_is_planned_or_refused_by_the_named_reply_bound(n: int) -> None:
    plan = ordinal_plan(digit_ordinal(n))
    room = MAX_EXISTING_INSTANCES + 1
    if n <= room:
        (group,) = plan.groups
        assert group.ordinal and group.required_total == n
        return
    assert not plan.groups
    assert set(plan.failures.values()) == {PlacementCode.REPLY_BOUNDS}
    assert set(plan.details.values()) == {
        f"{n} requested; one reply carries at most {room} boxes in total"
    }


# F6 at the binding: the ordinal reason needs the ordinal planner; without it the ordinal
# text is not a count at all.
@pytest.mark.parametrize("count", ["1000th", "thousandth", "99999th"])
def test_an_ordinal_over_the_grammar_gets_the_beyond_grammar_reason(count: str) -> None:
    plan = ordinal_plan(count)
    assert not plan.groups
    assert set(plan.failures.values()) == {PlacementCode.COUNT_BEYOND_GRAMMAR}
    other = ordinal_plan(count, LIMITS)
    assert PlacementCode.COUNT_BEYOND_GRAMMAR not in set(other.failures.values())


def test_a_compound_ordinal_over_the_grammar_gets_the_beyond_grammar_reason() -> None:
    plan = ordinal_plan("thousand and first")
    assert not plan.groups
    assert set(plan.failures.values()) == {PlacementCode.COUNT_BEYOND_GRAMMAR}


def test_the_protocol_bounds_are_named_constants_not_configuration() -> None:
    assert MAX_REPLY_BOXES == 64
    assert MAX_ADDED_INSTANCES == MAX_EXISTING_INSTANCES == MAX_REPLY_BOXES
    assert COUNT_GRAMMAR_MAX == 999


# A10 and A15: the capability and feasibility refusals carry their numbers.
def test_two_object_kinds_are_refused_naming_the_capability_limit() -> None:
    ledger, _, proposals = cat_case()
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts(MISSING, SAT, MISSING, ABSENT),
        proposals={**proposals, 0: add("bench")},
        policy=approved(),
        limits=LIMITS,
    )
    assert not plan.groups
    assert set(plan.failures.values()) <= {
        PlacementCode.TARGET_AMBIGUOUS,
        PlacementCode.LIMIT_EXCEEDED,
    }
    assert set(plan.details.values()) == {"one object kind per audit; 2 kinds requested"}


def test_a_feasibility_refusal_names_how_many_footprints_pass_the_check() -> None:
    ledger, verdict_tuple, proposals = count_case(
        count_ledger("a intact table, three cups on the table", "three cups")
    )
    wide = [[500, 480, 600, 580], [0, 0, 1000, 1000]]
    outcome = decide(
        ledger, verdict_tuple, proposals, count_reply(required_total=3, new_boxes=wide)
    )
    assert outcome.review_reason_codes() == (PlacementCode.SIZE_OUT_OF_BOUNDS.value,)
    assert outcome.detail_for(1) == "2 requested, 1 pass the footprint-size check"
