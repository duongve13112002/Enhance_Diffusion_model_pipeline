"""Decision 295 F1: count observation, the application comparison and the verifier wiring.

CPU only. Verifier replies are hand-written dictionaries or the labelled
``ScriptedTransport`` double; nothing here is live inference.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.count_claims import ClaimKind, CountClaim, read_claim
from image_correction.count_observation import (
    COMPARABLE_BOUNDS,
    CountBound,
    CountDirection,
    CountObservation,
    application_count,
    attested_match,
    attested_total,
    claim_agrees,
    compare_count,
    contradicts_claim,
    count_check_status,
    is_typed,
    observe_count,
    read_numerals,
    text_numerals,
)
from image_correction.generation_acceptance import build_generation_verification_request
from image_correction.observation_verify import (
    COUNT_REVISIONS,
    COUNT_SYSTEM_TEXT,
    GEN_COUNT_SYSTEM_TEXT,
    GEN_OBSERVATION_VERIFY_REVISION,
    OBSERVATION_VERIFY_REVISION,
    STRUCTURAL_VERIFY_REVISION,
    VERIFY_SYSTEM_TEXT,
    ObservationVerifyError,
    assemble_generation_verification_payload,
    assemble_verification_payload,
    edit_revision,
    generation_revision,
    verification_schema,
)
from image_correction.verification_contracts import RequirementCheck
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    observation_reply,
    real_verifier,
    tags_ledger,
)

YES = "yes - clearly shown"
DIFFERENT = "no - shown but different"
UNCLEAR = "cannot tell - hidden or unclear"
_STATUS_RANK = {
    RequirementStatus.SATISFIED: 0,
    RequirementStatus.UNVERIFIABLE: 1,
    RequirementStatus.VIOLATED: 2,
}

counts = st.integers(min_value=0, max_value=COUNT_VALUE_MAX)
maybe_counts = st.none() | counts
any_ints = st.none() | st.integers(min_value=-5, max_value=COUNT_VALUE_MAX + 5)
bounds = st.sampled_from(list(CountBound))
answers = st.sampled_from(
    [RequirementStatus.SATISFIED, RequirementStatus.VIOLATED, RequirementStatus.UNVERIFIABLE]
)
# Test-only recorded texts of the ledger entities a count is bound to (I3).
_NOUNS = ("apples", "mugs", "cups", "kittens")
texts = st.sampled_from(
    [
        "5",
        "5 apples",
        "three",
        "twenty one",
        "1,200",
        "3-4",
        "5 or 6",
        "五",
        "0",
        "1000",
        "apples",
        "drie",
        "two dozen",
    ]
)


# --- the application comparison ----------------------------------------------------------


@pytest.mark.parametrize(
    ("bound", "requested", "observed", "expected"),
    [
        (CountBound.EXACT, 5, 7, (CountDirection.SURPLUS, 2)),
        (CountBound.EXACT, 5, 3, (CountDirection.DEFICIT, -2)),
        (CountBound.EXACT, 5, 5, (CountDirection.MATCH, 0)),
        (CountBound.AT_LEAST, 5, 9, (CountDirection.MATCH, 0)),
        (CountBound.AT_LEAST, 5, 4, (CountDirection.DEFICIT, -1)),
        (CountBound.AT_MOST, 5, 2, (CountDirection.MATCH, 0)),
        (CountBound.AT_MOST, 5, 6, (CountDirection.SURPLUS, 1)),
        (CountBound.EXACT, 0, 0, (CountDirection.MATCH, 0)),
        (CountBound.RELATIVE, 2, 2, (CountDirection.UNKNOWN, None)),
        (CountBound.UNQUANTIFIED, None, 3, (CountDirection.UNKNOWN, None)),
        (CountBound.EXACT, None, 3, (CountDirection.UNKNOWN, None)),
        (CountBound.EXACT, 3, None, (CountDirection.UNKNOWN, None)),
        (CountBound.EXACT, 3, COUNT_VALUE_MAX + 1, (CountDirection.UNKNOWN, None)),
        (CountBound.EXACT, -1, 3, (CountDirection.UNKNOWN, None)),
    ],
)
def test_compare_count_table(
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    expected: tuple[CountDirection, int | None],
) -> None:
    assert compare_count(bound, requested, observed) == expected


@given(bound=bounds, requested=any_ints, observed=any_ints)
def test_property_comparison_is_the_bound_and_never_matches_without_two_numbers(
    bound: CountBound, requested: int | None, observed: int | None
) -> None:
    direction, delta = compare_count(bound, requested, observed)
    in_range = all(
        value is not None and 0 <= value <= COUNT_VALUE_MAX for value in (requested, observed)
    )
    comparable = bound in {CountBound.EXACT, CountBound.AT_LEAST, CountBound.AT_MOST}
    if not (comparable and in_range):
        assert (direction, delta) == (CountDirection.UNKNOWN, None)
        return
    assert requested is not None and observed is not None
    holds = {
        CountBound.EXACT: observed == requested,
        CountBound.AT_LEAST: observed >= requested,
        CountBound.AT_MOST: observed <= requested,
    }[bound]
    assert (direction is CountDirection.MATCH) is holds
    if holds:
        assert delta == 0
    else:
        assert delta == observed - requested != 0
        assert direction is (CountDirection.SURPLUS if delta > 0 else CountDirection.DEFICIT)


# --- typing against the requirement's own numerals ---------------------------------------


def _exact(number: int | None) -> CountClaim:
    """An exact claim of ``number``; ``None`` cites no number, so every numeral contradicts."""

    return CountClaim(ClaimKind.EXACT, number, number)


@pytest.mark.parametrize(
    ("text", "entity", "bound", "requested", "typed", "contradicted"),
    [
        ("5", "apples", CountBound.EXACT, 5, True, False),
        ("五", "猫", CountBound.EXACT, 5, True, False),
        ("5", "apples", CountBound.EXACT, 4, False, True),
        ("5", "apples", CountBound.UNQUANTIFIED, None, False, True),
        ("5 or 6", "apples", CountBound.EXACT, 5, False, True),
        ("1000", "apples", CountBound.EXACT, 999, False, True),
        # Attempt 3 (I1): the reply's form must be the claim the text reads.
        ("5 apples", "apples", CountBound.AT_MOST, 5, False, False),
        ("twenty-one balloons", "balloons", CountBound.AT_LEAST, 21, False, False),
        ("at least twenty-one balloons", "balloons", CountBound.AT_LEAST, 21, True, False),
        # Finding A: English word numerals 1..999 are read by the decision-278 grammar.
        ("three", "mugs", CountBound.EXACT, 3, True, False),
        ("three", "mugs", CountBound.UNQUANTIFIED, None, False, True),
        ("twenty one balloons", "balloons", CountBound.EXACT, 21, True, False),
        ("a hundred and one dalmatians", "dalmatians", CountBound.EXACT, 101, True, False),
        ("Nine hundred ninety nine", "mugs", CountBound.EXACT, 999, True, False),
        ("five", "mugs", CountBound.EXACT, 7, False, True),
        # Attempt 3: a second numeral or noun is outside the grammar, agreeing or not.
        ("3 and three cats", "cats", CountBound.EXACT, 3, False, False),
        ("3 and four cats", "cats", CountBound.EXACT, 3, False, True),
        ("two cats and three dogs", "cats", CountBound.EXACT, 2, False, True),
        # Unreadable: never typed; a numeral another reader reads still contradicts (I2).
        ("two dozen eggs", "eggs", CountBound.EXACT, 24, False, True),
        ("two dozen eggs", "eggs", CountBound.EXACT, 2, False, False),
        ("2 dozen eggs", "eggs", CountBound.EXACT, 2, False, False),
        ("three pairs of socks", "socks", CountBound.EXACT, 3, False, False),
        ("a third mug", "mug", CountBound.EXACT, 3, False, False),
        ("twenty-first mug", "mug", CountBound.EXACT, 21, False, False),
        ("three-legged stools", "stools", CountBound.EXACT, 3, False, False),
        ("a thousand birds", "birds", CountBound.EXACT, 999, False, False),
        ("ｔｈｒｅｅ cups", "cups", CountBound.EXACT, 3, False, False),  # noqa: RUF001
        ("twenty 1 cups", "cups", CountBound.EXACT, 21, False, True),
        # Finding G2: the digit stays readable beside an unreadable English part.
        ("3 mugs on the first shelf", "mugs", CountBound.EXACT, 7, False, True),
        ("3 mugs on the first shelf", "mugs", CountBound.EXACT, 3, False, False),
        ("3 mugs on a couple of plates", "mugs", CountBound.EXACT, 7, False, True),
        ("2 cats with three-legged stool", "cats", CountBound.EXACT, 7, False, True),
        ("5 cats, half of them black", "cats", CountBound.EXACT, 7, False, True),
        ("five cats on the first shelf", "cats", CountBound.EXACT, 7, False, True),
        ("1,200 grains and 3 cups", "cups", CountBound.EXACT, 7, False, True),
        # A language without a reader (Dutch) stays untyped; a German or Vietnamese numeral
        # types with the application-read claim of its bound entity.
        ("drei Äpfel", "Äpfel", CountBound.EXACT, 3, True, False),
        ("drie appels", "appels", CountBound.EXACT, 3, False, False),
        ("ba quả táo", "táo", CountBound.EXACT, 3, True, False),
        ("1,200", "apples", CountBound.EXACT, 200, False, False),
        ("3-4", "apples", CountBound.EXACT, 3, False, False),
        ("2", "apples", CountBound.RELATIVE, 2, False, False),
    ],
)
def test_typing_needs_every_readable_numeral_to_be_the_number(
    text: str,
    entity: str,
    bound: CountBound,
    requested: int | None,
    typed: bool,
    contradicted: bool,
) -> None:
    assert is_typed(text, bound, requested, (entity,)) is typed
    # I3: without a bound entity nothing types.
    assert not is_typed(text, bound, requested)
    # A reading of its own number as the observed count.
    assert contradicts_claim(text, _exact(requested)) is contradicted


@given(
    answer=answers,
    text=texts,
    entities=st.sampled_from([(), ("apples",), ("apples", "mugs")]),
    bound=bounds,
    requested=maybe_counts,
    observed=maybe_counts,
)
def test_property_the_count_reading_only_ever_demotes_a_satisfied_answer(
    answer: RequirementStatus,
    text: str,
    entities: tuple[str, ...],
    bound: CountBound,
    requested: int | None,
    observed: int | None,
) -> None:
    observation = observe_count(text, bound, requested, observed, entities)
    status = count_check_status(answer, text, observation, entities)
    assert status in {answer, RequirementStatus.UNVERIFIABLE}
    assert _STATUS_RANK[status] >= _STATUS_RANK[answer]
    if status is RequirementStatus.SATISFIED:
        # A pass needs one bound subject, the application's claim of the whole text that the
        # reply agrees with, no contradicting numeral and an observed count the claim admits.
        claim = read_claim(text, entities)
        assert len(entities) == 1 and claim is not None and observed is not None
        assert claim_agrees(claim, bound, requested)
        assert not contradicts_claim(text, claim)
        assert claim.admits(observed) and observation.direction is CountDirection.MATCH
    if attested_match(text, observation, entities):
        assert observation.typed and observation.direction is CountDirection.MATCH
        assert bound is CountBound.EXACT and requested == observed == attested_total(text, entities)


# An independent English speller (test-only) for the word-numeral property.
_SMALL = (
    "",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def spell(number: int, *, article: bool, conjunction: bool, hyphen: bool) -> str:
    hundreds, rest = divmod(number, 100)
    words: list[str] = []
    if hundreds:
        words.append("a hundred" if article and hundreds == 1 else f"{_SMALL[hundreds]} hundred")
        if rest and conjunction:
            words.append("and")
    if 0 < rest < 20:
        words.append(_SMALL[rest])
    elif rest:
        tens, unit = divmod(rest, 10)
        joint = "-" if hyphen else " "
        words.append(_TENS[tens] + (joint + _SMALL[unit] if unit else ""))
    return " ".join(words)


@given(
    number=st.integers(min_value=1, max_value=COUNT_VALUE_MAX),
    other=counts,
    article=st.booleans(),
    conjunction=st.booleans(),
    hyphen=st.booleans(),
    capital=st.booleans(),
    noun=st.sampled_from(["", "mugs", "red apples on the table.", "cats, each wearing a hat"]),
)
def test_property_an_english_word_numeral_types_its_value_and_contradicts_any_other(
    number: int,
    other: int,
    article: bool,
    conjunction: bool,
    hyphen: bool,
    capital: bool,
    noun: str,
) -> None:
    # Finding A: every English word numeral of the reader's range (1..999) types as itself,
    # exact and alone or before its bound noun only (attempt 3: no location or clause tail).
    text = f"{spell(number, article=article, conjunction=conjunction, hyphen=hyphen)} {noun}"
    text = text.strip().capitalize() if capital else text.strip()
    entity = ("mugs",)
    assert text_numerals(text) == (number,)
    assert application_count(text) == number
    assert is_typed(text, CountBound.EXACT, number, entity) is (noun in {"", "mugs"})
    for bound in (CountBound.AT_LEAST, CountBound.AT_MOST):
        assert not is_typed(text, bound, number, entity)
    assert not contradicts_claim(text, _exact(number))
    if other != number:
        # A reading of any other number is contradicted, so a satisfied answer demotes.
        assert contradicts_claim(text, _exact(other))
        reading = observe_count(text, CountBound.EXACT, other, other, entity)
        status = count_check_status(RequirementStatus.SATISFIED, text, reading, entity)
        assert status is RequirementStatus.UNVERIFIABLE
        assert not attested_match(text, reading, ("mugs", "red apples", "cats"))


_UNREADABLE_PARTS = (
    "on the first shelf",
    "on a couple of plates",
    "beside a three-legged stool",
    "half of them black",
    "near 1,200 grains",
    "next to ｔｈｒｅｅ cups",  # noqa: RUF001
    "a thousand times",
    "in 3-4 rows",
    "under the twenty-first lamp",
)


@given(
    number=st.integers(min_value=1, max_value=COUNT_VALUE_MAX),
    words=st.booleans(),
    part=st.sampled_from(_UNREADABLE_PARTS),
    before=st.booleans(),
    bound=bounds,
    requested=maybe_counts,
    observed=counts,
)
def test_property_i2_an_unreadable_part_never_hides_a_readable_numeral(
    number: int,
    words: bool,
    part: str,
    before: bool,
    bound: CountBound,
    requested: int | None,
    observed: int,
) -> None:
    # I2 (finding G2): each reader and each numeral counts on its own; the unreadable part
    # leaves the text untyped but never removes the readable numeral's contradiction.
    numeral = spell(number, article=False, conjunction=True, hyphen=False) if words else number
    text = f"{part}, {numeral} mugs" if before else f"{numeral} mugs {part}"
    reading = read_numerals(text)
    assert number in reading.values
    assert not reading.complete
    assert text_numerals(text) is None and application_count(text) is None
    # Attempt 3: the part is outside the grammar, so even its bound noun never stands.
    observation = observe_count(text, bound, requested, observed, ("mugs",))
    status = count_check_status(RequirementStatus.SATISFIED, text, observation, ("mugs",))
    assert status is RequirementStatus.UNVERIFIABLE
    assert not observation.typed
    assert not attested_match(text, observation, ("mugs",))


@given(text=texts, bound=st.sampled_from(sorted(COMPARABLE_BOUNDS)), observed=maybe_counts)
def test_property_a_comparable_form_without_a_number_never_stands(
    text: str, bound: CountBound, observed: int | None
) -> None:
    # Finding F-01: whatever the text, the bound has no number to compare, so no pass.
    reading = observe_count(text, bound, None, observed)
    assert count_check_status(RequirementStatus.SATISFIED, text, reading) is (
        RequirementStatus.UNVERIFIABLE
    )
    with pytest.raises(ValidationError, match="count"):
        RequirementCheck(requirement_id="req_a", status="satisfied", evidence="e", count=reading)


_S, _U = RequirementStatus.SATISFIED, RequirementStatus.UNVERIFIABLE


@pytest.mark.parametrize(
    ("text", "entity", "bound", "requested", "observed", "expected"),
    [
        ("5", "apples", CountBound.EXACT, 5, 5, _S),
        ("5", "apples", CountBound.EXACT, 5, 7, _U),
        ("5", "apples", CountBound.EXACT, 5, None, _U),
        ("5", "apples", CountBound.EXACT, 4, 4, _U),
        ("5", "apples", CountBound.UNQUANTIFIED, None, 5, _U),
        ("three", "mugs", CountBound.EXACT, 3, 3, _S),
        ("three", "mugs", CountBound.EXACT, 3, 4, _U),
        ("three", "mugs", CountBound.UNQUANTIFIED, None, 3, _U),
        # F-03: a comparable form without a number never stands.
        ("three", "mugs", CountBound.EXACT, None, 3, _U),
        # F-01: no readable numeral to contradict; the missing number alone demotes.
        ("drie", "mugs", CountBound.EXACT, None, 3, _U),
        ("apples", "apples", CountBound.AT_LEAST, None, 3, _U),
        ("apples", "apples", CountBound.AT_MOST, None, 0, _U),
        # Attempt 3: a text without a claim (no number, a relative form) is never compared.
        ("drie", "mugs", CountBound.UNQUANTIFIED, None, 3, _U),
        ("2", "mugs", CountBound.RELATIVE, 2, 6, _U),
        ("2", "mugs", CountBound.RELATIVE, 2, 2, _U),
        # Finding A: a misread English word numeral is contradicted.
        ("five", "mugs", CountBound.EXACT, 7, 7, _U),
        # Attempt 3 (I1): the application compares the observed count with its own claim.
        ("at least 3 mugs", "mugs", CountBound.AT_LEAST, 3, 5, _S),
        ("at least 3 mugs", "mugs", CountBound.AT_LEAST, 3, 3, _S),
        ("at least 3 mugs", "mugs", CountBound.AT_LEAST, 3, 2, _U),
        ("at least 3 mugs", "mugs", CountBound.EXACT, 3, 3, _U),
        ("at most 3 mugs", "mugs", CountBound.AT_MOST, 3, 1, _S),
        ("at most 3 mugs", "mugs", CountBound.AT_MOST, 3, 4, _U),
        ("3 mugs", "mugs", CountBound.AT_LEAST, 3, 3, _U),
        ("3 mugs", "mugs", CountBound.AT_LEAST, 7, 7, _U),
        # Finding G2: "3" read and counted as 7 never stands beside an unreadable part.
        ("3 mugs on the first shelf", "mugs", CountBound.EXACT, 7, 7, _U),
        ("3 mugs on a couple of plates", "mugs", CountBound.EXACT, 7, 7, _U),
        ("2 cats with three-legged stool", "cats", CountBound.EXACT, 7, 7, _U),
        ("5 cats, half of them black", "cats", CountBound.EXACT, 7, 7, _U),
        # Attempt 3: a location tail is outside the grammar even where the numbers agree.
        ("3 mugs on the first shelf", "mugs", CountBound.EXACT, 3, 3, _U),
        # Residual G3: the pronoun "one" is read as 1, so this reading never stands.
        ("three cats, one of them black", "cats", CountBound.EXACT, 3, 3, _U),
    ],
)
def test_a_satisfied_answer_stands_only_on_a_consistent_count(
    text: str,
    entity: str,
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    expected: RequirementStatus,
) -> None:
    observation = observe_count(text, bound, requested, observed, (entity,))
    assert count_check_status(_S, text, observation, (entity,)) is expected
    # I3: without the bound entity nothing stands.
    assert count_check_status(_S, text, observe_count(text, bound, requested, observed)) is _U


def _attests(
    text: str,
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    entity: str,
    entity_names: tuple[str, ...] = (),
) -> bool:
    reading = observe_count(text, bound, requested, observed, (entity,))
    return attested_match(text, reading, (entity,), entity_names)


def test_attested_match_needs_a_typed_exact_match() -> None:
    assert _attests("5 apples", CountBound.EXACT, 5, 5, "apples")
    assert _attests("three mugs", CountBound.EXACT, 3, 3, "mugs")
    assert _attests("there are exactly 4 cups.", CountBound.EXACT, 4, 4, "cups")
    assert not _attests("drei Becher", CountBound.EXACT, 3, 3, "Becher")
    # Finding B: a lenient bound the reply chose is a match, but never attested.
    assert not _attests("3 mugs", CountBound.AT_LEAST, 3, 5, "mugs")
    assert not _attests("3 mugs", CountBound.AT_MOST, 3, 1, "mugs")
    assert not _attests("5 apples", CountBound.EXACT, 5, 6, "apples")
    assert not _attests("5 apples", CountBound.EXACT, 5, None, "apples")
    assert not attested_match("5 apples", None, ("apples",))
    # Attempt 3: the decision-278 grammar still reads a location tail on a ledger entity,
    # but the allowlist leaves the reading untyped, so it never attests.
    text = "3 mugs on the table"
    assert attested_total(text, ("mugs",), ("the table",)) == 3
    assert not observe_count(text, CountBound.EXACT, 3, 3, ("mugs",)).typed
    assert not _attests(text, CountBound.EXACT, 3, 3, "mugs", ("the table",))


# Finding G1: comparators, negations and other languages, each reply an exact match of 2.
_UNATTESTED = (
    "fewer than 2 apples",
    "more than two apples",
    "not two apples",
    "höchstens 2 Äpfel",
    "at least 3 mugs",
    "no more than 2 apples",
    "up to two apples",
    "two apples or fewer",
    "two or more apples",
    "almost two apples",
    "two apples at most",
    "two more apples",
    "2 or 3 apples",
    "the cat has 2 kittens",
)


@pytest.mark.parametrize("text", _UNATTESTED)
def test_a_text_the_grammar_rejects_never_attests(text: str) -> None:
    assert attested_total(text, _NOUNS) is None
    for number in {*read_numerals(text).values, 2}:
        for noun in _NOUNS:
            assert not _attests(text, CountBound.EXACT, number, number, noun)


_COMPARATORS = (
    "fewer than",
    "less than",
    "more than",
    "greater than",
    "at least",
    "at most",
    "no more than",
    "no fewer than",
    "not",
    "never",
    "up to",
    "under",
    "over",
    "about",
    "almost",
    "nearly",
    "höchstens",
    "mindestens",
    "không quá",
)


@given(
    number=st.integers(min_value=1, max_value=COUNT_VALUE_MAX),
    words=st.booleans(),
    lead=st.sampled_from(_COMPARATORS),
    noun=st.sampled_from(["apples", "red mugs", "Äpfel", "cats on the table"]),
    bound=bounds,
    requested=maybe_counts,
    observed=maybe_counts,
)
def test_property_i1_the_reply_never_supplies_an_attested_bound(
    number: int,
    words: bool,
    lead: str,
    noun: str,
    bound: CountBound,
    requested: int | None,
    observed: int | None,
) -> None:
    # I1: a text outside the exact count grammar never attests, whatever the reply reads;
    # an attestation is always the application's own exact total.
    numeral = spell(number, article=False, conjunction=True, hyphen=True) if words else number
    text = f"{lead} {numeral} {noun}"
    entity = (noun.removesuffix(" on the table"),)
    reading = observe_count(text, bound, requested, observed, entity)
    # Attempt 3: no lead of the list reads as an exact claim, so an exact reply never types.
    assert not observe_count(text, CountBound.EXACT, number, number, entity).typed
    assert attested_total(text, entity, ("the table",)) is None
    assert not attested_match(text, reading, entity, ("the table",))
    plain = f"{numeral} {noun}"
    plain_reading = observe_count(plain, bound, requested, observed, entity)
    if attested_match(plain, plain_reading, entity, ("the table",)):
        assert bound is CountBound.EXACT
        assert requested == observed == attested_total(plain, entity, ("the table",)) == number


# Finding H1 (I3): a word of absence, shortfall or distribution after the bound entity's noun.
_H1_TEXTS = (
    ("2 apples removed", "apples"),
    ("2 apples missing", "apples"),
    ("2 apples gone", "apples"),
    ("2 apples short", "apples"),
    ("2 apples apiece", "apples"),
    ("3 mugs deleted", "mugs"),
    ("3 mugs hidden", "mugs"),
    ("the 3 mugs removed", "mugs"),
)


@pytest.mark.parametrize(("text", "entity"), _H1_TEXTS)
def test_a_count_of_another_noun_than_the_bound_entity_never_attests(
    text: str, entity: str
) -> None:
    (number,) = read_numerals(text).values
    reading = observe_count(text, CountBound.EXACT, number, number, (entity,))
    # Attempt 3: the allowlist already leaves the reading untyped; a forged typed copy
    # still meets the bound-noun rule of the attestation.
    assert not reading.typed
    forged = reading.model_copy(update={"typed": True})
    assert attested_total(text, (entity,)) is None
    assert not attested_match(text, forged, (entity,))


def test_the_counted_noun_must_be_a_bound_entity() -> None:
    for bound in [("apples",), ("an apple",)]:
        assert attested_match(
            "2 apples", observe_count("2 apples", CountBound.EXACT, 2, 2, bound), bound
        )
    # Attempt 3: two bound subjects read no claim (PM decision pending user review), so the
    # reading is untyped though the decision-278 grammar resolves the noun.
    both = ("pears", "apples")
    assert attested_total("2 apples", both) == 2
    assert not attested_match(
        "2 apples", observe_count("2 apples", CountBound.EXACT, 2, 2, both), both
    )
    # Unbound, another noun, another modifier or an uncertified recorded text.
    forged = observe_count("2 apples", CountBound.EXACT, 2, 2, ("apples",))
    for bound in [(), ("pears",), ("red apples",), ("apples removed",), ("2 apples",)]:
        assert attested_total("2 apples", bound) is None
        assert not attested_match("2 apples", forged, bound)
        # An entity text citing the claim's own number ("2 apples") still types (decision (g)).
        assert observe_count("2 apples", CountBound.EXACT, 2, 2, bound).typed is (
            bound == ("2 apples",)
        )


_WORDS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8)
_H1_WORDS = (
    "removed",
    "deleted",
    "erased",
    "missing",
    "gone",
    "hidden",
    "absent",
    "replaced",
    "short",
    "extra",
    "apiece",
    "each",
)


@given(
    number=st.integers(min_value=1, max_value=COUNT_VALUE_MAX),
    words=st.booleans(),
    entity=st.sampled_from(["apples", "an apple", "red mugs"]),
    other=st.lists(st.sampled_from(_H1_WORDS) | _WORDS, min_size=1, max_size=3),
    after_entity=st.booleans(),
)
def test_property_i3_only_the_bound_entity_is_ever_counted(
    number: int, words: bool, entity: str, other: list[str], after_entity: bool
) -> None:
    # I3 (finding H1): the counted noun phrase is the bound entity's recorded text or the
    # count never attests: the entity's noun with any word after it, or any other noun.
    numeral = spell(number, article=False, conjunction=True, hyphen=False) if words else number
    noun = entity.removeprefix("an ")
    exact = f"{numeral} {noun}"
    reading = observe_count(exact, CountBound.EXACT, number, number, (entity,))
    assert reading.typed and attested_match(exact, reading, (entity,))
    if after_entity:
        # The grammar's affirmative tails keep the bound noun ("2 apples are present").
        assume(tuple(other) not in {("are", "present"), ("are", "playing", "together")})
        text = f"{numeral} {noun} {' '.join(other)}"
    else:
        assume(not any(word.startswith(("appl", "mug")) for word in other))
        text = f"{numeral} {' '.join(other)}"
    reading = observe_count(text, CountBound.EXACT, number, number, (entity,))
    assert attested_total(text, (entity,)) is None
    assert not attested_match(text, reading, (entity,))


# --- the recorded observation ------------------------------------------------------------


def _observation(**update: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "form": "exact",
        "requested": 5,
        "observed": 7,
        "typed": True,
        "direction": "surplus",
        "delta": 2,
    }
    values.update(update)
    return values


@pytest.mark.parametrize(
    "update",
    [
        {"direction": "match", "delta": 0},
        {"delta": 3},
        {"direction": "deficit", "delta": -2},
        {"typed": True, "form": "unquantified", "requested": None, "direction": "unknown"},
        {"observed": True},
        {"observed": 7.0},
        {"observed": "7"},
        {"requested": COUNT_VALUE_MAX + 1},
        {"observed": -1},
        {"typed": 1},
        {"extra": "field"},
    ],
)
def test_a_forged_or_malformed_observation_is_refused(update: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CountObservation.model_validate(_observation(**update))


def test_the_observation_round_trips_through_json() -> None:
    observation = observe_count("5", CountBound.EXACT, 5, 7, ("foxes",))
    dumped = observation.model_dump(mode="json")
    assert dumped == _observation()
    assert CountObservation.model_validate(dumped) == observation


def test_a_check_cannot_pass_a_surplus_or_an_uncounted_reading() -> None:
    def check(status: str, observation: dict[str, Any]) -> RequirementCheck:
        return RequirementCheck.model_validate(
            {"requirement_id": "req_a", "status": status, "evidence": "e", "count": observation}
        )

    with pytest.raises(ValidationError, match="count"):
        check("satisfied", _observation())
    unknown = _observation(observed=None, direction="unknown", delta=None)
    with pytest.raises(ValidationError, match="count"):
        check("satisfied", unknown)
    # F-01: a comparable form with no number compares as unknown and cannot be satisfied.
    unstated = _observation(
        requested=None, observed=3, typed=False, direction="unknown", delta=None
    )
    with pytest.raises(ValidationError, match="count"):
        check("satisfied", unstated)
    unquantified = {**unstated, "form": "unquantified"}
    assert check("satisfied", unquantified).count is not None
    assert check("violated", _observation()).count is not None
    assert check("unverifiable", unknown).count is not None
    plain = RequirementCheck.model_validate(
        {"requirement_id": "req_a", "status": "satisfied", "evidence": "e"}
    )
    assert "count" not in plain.model_dump(mode="json")


# --- schema, revisions and assembly ------------------------------------------------------

_COUNT_ROWS = (
    ("req_a", "a fox", True, True, RequirementKind.ENTITY),
    ("req_b", "5", True, True, RequirementKind.COUNT),
)


def _rows(rows: tuple[tuple[str, str, bool, bool, RequirementKind], ...]) -> Any:
    return tuple((text, applicable, kind) for _, text, _, applicable, kind in rows)


def _reply(**count: Any) -> dict[str, Any]:
    item = {
        "requirement": "5",
        "evidence": "Seven foxes are visible.",
        "requested_form": "exactly",
        "requested_number": 5,
        "counted": 5,
        "answer": YES,
    }
    item.update(count)
    return {
        "r0": {"requirement": "a fox", "evidence": "A fox is visible.", "answer": YES},
        "r1": item,
        "other": {"evidence": "Nothing else.", "answer": "no other damage"},
    }


# The COUNT row is bound to the ENTITY row's recorded text (I3).
_COUNT_ENTITIES = {"req_b": ("a fox",)}


def _assemble(
    reply: dict[str, Any], *, generation: bool = False, bound: bool = True
) -> dict[str, Any]:
    entities = _COUNT_ENTITIES if bound else None
    if generation:
        return assemble_generation_verification_payload(
            reply, requirements=_COUNT_ROWS, count_entities=entities
        )
    return assemble_verification_payload(
        reply, requirements=_COUNT_ROWS, preservation_goals=(), count_entities=entities
    )


def test_count_items_read_the_count_before_the_answer() -> None:
    edit = verification_schema(_rows(_COUNT_ROWS), ())["properties"]
    generation = verification_schema(_rows(_COUNT_ROWS), (), generation=True)["properties"]
    assert edit["r1"]["required"] == [
        "requirement",
        "evidence",
        "requested_form",
        "requested_number",
        "counted",
        "answer",
    ]
    assert "more or fewer than in SOURCE" in edit["r1"]["properties"]["requested_form"]["enum"]
    forms = generation["r1"]["properties"]["requested_form"]["enum"]
    assert "more or fewer than in SOURCE" not in forms
    assert set(edit["r0"]["properties"]) == {"requirement", "evidence", "answer"}


def test_only_a_call_that_asks_a_count_changes_revision() -> None:
    plain = (("a fox", True, RequirementKind.ENTITY),)
    skipped = (*plain, ("5", False, RequirementKind.COUNT))
    for rows in (plain, skipped):
        assert edit_revision(rows, structural=False) == OBSERVATION_VERIFY_REVISION
        assert edit_revision(rows, structural=True) == STRUCTURAL_VERIFY_REVISION
        assert generation_revision(rows) == GEN_OBSERVATION_VERIFY_REVISION
    counted = _rows(_COUNT_ROWS)
    assert edit_revision(counted, structural=False) == "OBSERVATION_VERIFY_V04"
    assert edit_revision(counted, structural=True) == "OBSERVATION_VERIFY_V05"
    assert generation_revision(counted) == "GEN_OBSERVATION_VERIFY_V02"
    # Decision 302c: only a call that also asks a SOURCE count takes V06/V07.
    sourced = frozenset({1})
    assert edit_revision(counted, structural=False, sources=sourced) == "OBSERVATION_VERIFY_V06"
    assert edit_revision(counted, structural=True, sources=sourced) == "OBSERVATION_VERIFY_V07"
    assert {
        "OBSERVATION_VERIFY_V04",
        "OBSERVATION_VERIFY_V05",
        "OBSERVATION_VERIFY_V06",
        "OBSERVATION_VERIFY_V07",
        "GEN_OBSERVATION_VERIFY_V02",
    } == COUNT_REVISIONS


@pytest.mark.parametrize(
    ("count", "status", "direction", "delta"),
    [
        ({}, "satisfied", "match", 0),
        ({"counted": 7}, "unverifiable", "surplus", 2),
        ({"counted": 7, "answer": DIFFERENT}, "violated", "surplus", 2),
        ({"counted": 3, "answer": DIFFERENT}, "violated", "deficit", -2),
        ({"counted": "unknown"}, "unverifiable", "unknown", None),
        ({"counted": COUNT_VALUE_MAX + 1}, "unverifiable", "unknown", None),
        ({"requested_number": 4, "counted": 4}, "unverifiable", "match", 0),
        (
            {"requested_form": "no number", "requested_number": "none"},
            "unverifiable",
            "unknown",
            None,
        ),
        ({"answer": UNCLEAR}, "unverifiable", "match", 0),
        # I1 (attempt 3): the text reads exactly 5, so a lenient reply form never agrees.
        ({"requested_form": "at least", "counted": 9}, "unverifiable", "match", 0),
        ({"requested_form": "at least", "counted": 5}, "unverifiable", "match", 0),
    ],
)
def test_the_application_compares_and_records_the_count(
    count: dict[str, Any], status: str, direction: str, delta: int | None
) -> None:
    check = _assemble(_reply(**count))["checks"][1]
    assert check["status"] == status
    assert check["count"]["direction"] == direction
    assert check["count"]["delta"] == delta


@pytest.mark.parametrize("generation", [False, True])
def test_an_assembly_without_the_bound_entity_never_stands(generation: bool) -> None:
    # I3 (attempt 3): the edit wire carries no bound entity yet (residual), so its COUNT
    # checks are unverifiable; the generation wire passes them (generation_acceptance).
    assert _assemble(_reply(), generation=generation)["checks"][1]["status"] == "satisfied"
    unbound = _assemble(_reply(), generation=generation, bound=False)["checks"][1]
    assert unbound["status"] == "unverifiable"
    assert unbound["count"]["typed"] is False


def test_a_surplus_answered_yes_never_accepts() -> None:
    assembled = _assemble(_reply(counted=7))
    assert assembled["recommendation"] == "review"
    assert assembled["uncertainties"]


@pytest.mark.parametrize(
    "count",
    [
        {"counted": True},
        {"counted": 5.0},
        {"counted": "5"},
        {"counted": "none"},
        {"requested_number": "unknown"},
        {"requested_number": None},
        {"requested_form": "exact"},
        {"requested_form": "about"},
        {"answer": "yes - forbidden item absent"},
    ],
)
def test_a_malformed_count_refuses_the_reply(count: dict[str, Any]) -> None:
    with pytest.raises(ObservationVerifyError):
        _assemble(_reply(**count))


def test_a_count_item_without_its_count_fields_refuses_the_reply() -> None:
    reply = _reply()
    for key in ("requested_form", "requested_number", "counted"):
        partial = json.loads(json.dumps(reply))
        partial["r1"].pop(key)
        with pytest.raises(ObservationVerifyError, match="malformed"):
            _assemble(partial)


def test_generation_refuses_the_relative_source_form() -> None:
    relative = _reply(requested_form="more or fewer than in SOURCE")
    # Attempt 3: an edit's relative form is read but never compared (no SOURCE count).
    assert _assemble(relative)["checks"][1]["status"] == "unverifiable"
    with pytest.raises(ObservationVerifyError, match="form"):
        _assemble(relative, generation=True)


def test_count_texts_type_against_the_ledger_text_not_the_label() -> None:
    # The judged label adds a subject whose numeral must not type or contradict the count.
    rows = (("req_b", "three (about: 2 litre bottle)", True, True, RequirementKind.COUNT),)
    item = {
        "requirement": "three (about: 2 litre bottle)",
        "evidence": "Three bottles.",
        "requested_form": "exactly",
        "requested_number": 3,
        "counted": 3,
        "answer": YES,
    }
    reply = {"r0": item, "other": {"evidence": "Nothing.", "answer": "no other damage"}}
    bound = {"req_b": ("bottles",)}
    by_label = assemble_generation_verification_payload(
        reply, requirements=rows, count_entities=bound
    )
    assert by_label["checks"][0]["status"] == "unverifiable"
    by_text = assemble_generation_verification_payload(
        reply, requirements=rows, count_texts={"req_b": "three"}, count_entities=bound
    )
    assert by_text["checks"][0]["status"] == "satisfied"


# --- verifier call wiring ----------------------------------------------------------------


def _generation_request(source: tuple[str, Any]) -> Any:
    prompt, ledger = source
    return build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0, "red"),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )


def test_generation_request_types_counts_against_the_raw_ledger_text() -> None:
    request = _generation_request(tags_ledger("entity:horse, count:5 horses"))
    counted = [item for item in request.requirements if item.kind is RequirementKind.COUNT]
    assert counted and all(item.count_text for item in counted)
    _prompt, ledger = tags_ledger("entity:horse, count:5 horses")
    raw = {item.id: item.text for item in ledger.requirements}
    assert all(item.count_text == raw[item.requirement_id] for item in counted)
    assert all(
        item.count_text is None
        for item in request.requirements
        if item.kind is not RequirementKind.COUNT
    )


def test_count_free_generation_call_is_unchanged() -> None:
    request = _generation_request(tags_ledger("entity:horse, attribute:black fur"))
    call = real_verifier(ScriptedTransport()).build_generation_call(request)
    assert call.prompt_revision == GEN_OBSERVATION_VERIFY_REVISION
    assert GEN_COUNT_SYSTEM_TEXT not in call.system_text
    assert all(
        "counted" not in item["properties"] for item in call.response_schema["properties"].values()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("bound", [True, False])
async def test_a_live_generation_surplus_is_recorded_and_never_passes(bound: bool) -> None:
    # A planner ledger binds "Five horses" to "horses" by span; a tags count is never bound,
    # so its surplus is recorded but untyped (PM decision pending user review (i)).
    source = (
        count_ledger("Five horses.", (("entity", "horses"), ("count", "Five horses")))
        if bound
        else tags_ledger("entity:horse, count:5 horses")
    )
    request = _generation_request(source)
    index = next(
        i for i, item in enumerate(request.requirements) if item.kind is RequirementKind.COUNT
    )

    def per_call(call: Any) -> str:
        reply = json.loads(observation_reply(call, None))
        reply[f"r{index}"].update(requested_number=5, counted=7, answer=YES)
        return json.dumps(reply)

    transport = ScriptedTransport(per_call=per_call)
    report = await real_verifier(transport).verify_generation_live(request)
    assert report.provenance.prompt_revision == "GEN_OBSERVATION_VERIFY_V02"
    assert transport.calls[0].system_text.endswith(GEN_COUNT_SYSTEM_TEXT)
    check = report.payload.checks[index]
    assert check.status is RequirementStatus.UNVERIFIABLE
    assert check.count is not None
    assert (check.count.direction, check.count.delta, check.count.typed) == (
        CountDirection.SURPLUS,
        2,
        bound,
    )
    assert report.payload.recommendation.value != "accept"


def test_edit_system_text_gains_the_count_text_only_for_counts() -> None:
    assert COUNT_SYSTEM_TEXT not in VERIFY_SYSTEM_TEXT
    assert "SOURCE" in COUNT_SYSTEM_TEXT and "SOURCE" not in GEN_COUNT_SYSTEM_TEXT
