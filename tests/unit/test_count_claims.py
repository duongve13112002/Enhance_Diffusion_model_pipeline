"""R3-COUNT-READING: the count claims the application reads (decisions 298e, 299d).

The application reads the form and the number(s) of a COUNT requirement itself, only for the
whole text, only in a supported language and only for the recorded text of a bound ledger
entity (I3). Every other text reads as ``None`` and keeps the strict equality rule.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementStatus
from image_correction.count_claims import CLAIM_LANGUAGES, ClaimKind, CountClaim, read_claim
from image_correction.count_observation import (
    CountBound,
    count_check_status,
    is_typed,
    observe_count,
)
from tests.unit.spelling_oracles import RANGES, SPELLERS

E, L, M, R, F = (
    ClaimKind.EXACT,
    ClaimKind.AT_LEAST,
    ClaimKind.AT_MOST,
    ClaimKind.RANGE,
    ClaimKind.MORE,
)

# language, entity, text, kind, low, high, amount (test-only recorded phrasings)
_CLAIMS = [
    ("en", "mugs", "three mugs", E, 3, 3, None),
    ("en", "mugs", "exactly three mugs", E, 3, 3, None),
    ("en", "mugs", "at least three mugs", L, 3, None, None),
    ("en", "mugs", "three or more mugs", L, 3, None, None),
    ("en", "mugs", "at most 4 mugs", M, None, 4, None),
    ("en", "mugs", "no more than three mugs", M, None, 3, None),
    ("en", "mugs", "three or fewer mugs", M, None, 3, None),
    ("en", "mugs", "between two and four mugs", R, 2, 4, None),
    ("en", "mugs", "from 2 to 4 mugs", R, 2, 4, None),
    ("en", "mugs", "2-4 mugs", R, 2, 4, None),
    ("en", "mugs", "add two more mugs", F, None, None, 2),
    ("en", "mugs", "remove two mugs", ClaimKind.FEWER, None, None, 2),
    ("vi", "cốc", "ba cái cốc", E, 3, 3, None),
    ("vi", "cốc", "ít nhất ba cái cốc", L, 3, None, None),
    ("vi", "cốc", "ba cái cốc trở lên", L, 3, None, None),
    ("vi", "cốc", "tối đa 4 chiếc cốc", M, None, 4, None),
    ("vi", "cốc", "từ hai đến bốn cái cốc", R, 2, 4, None),
    ("vi", "cốc", "thêm hai cái cốc", F, None, None, 2),
    ("id", "cangkir", "minimal tiga cangkir", L, 3, None, None),
    ("id", "cangkir", "paling banyak tiga cangkir", M, None, 3, None),
    ("id", "cangkir", "dua sampai empat cangkir", R, 2, 4, None),
    ("id", "cangkir", "kurangi dua cangkir", ClaimKind.FEWER, None, None, 2),
    ("ru", "кружки", "три кружки", E, 3, 3, None),
    ("ru", "кружки", "минимум три кружки", L, 3, None, None),
    ("ru", "кружки", "максимум три кружки", M, None, 3, None),
    ("ru", "кружки", "добавь две кружки", F, None, None, 2),
    ("de", "Tassen", "mindestens drei Tassen", L, 3, None, None),
    ("de", "Tassen", "höchstens drei Tassen", M, None, 3, None),
    ("de", "Tassen", "zwischen zwei und vier Tassen", R, 2, 4, None),
    ("de", "Tassen", "zwei bis vier Tassen", R, 2, 4, None),
    ("de", "Tassen", "drei oder mehr Tassen", L, 3, None, None),
    ("es", "tazas", "al menos tres tazas", L, 3, None, None),
    ("es", "tazas", "como máximo tres tazas", M, None, 3, None),
    ("es", "tazas", "de dos a cuatro tazas", R, 2, 4, None),
    ("es", "tazas", "quita dos tazas", ClaimKind.FEWER, None, None, 2),
    ("pt", "xícaras", "pelo menos três xícaras", L, 3, None, None),
    ("pt", "xícaras", "no máximo três xícaras", M, None, 3, None),
    ("pt", "xícaras", "entre duas e quatro xícaras", R, 2, 4, None),
    ("it", "tazze", "almeno tre tazze", L, 3, None, None),
    ("it", "tazze", "al massimo tre tazze", M, None, 3, None),
    ("it", "tazze", "da due a quattro tazze", R, 2, 4, None),
    ("fr", "tasses", "au moins trois tasses", L, 3, None, None),
    ("fr", "tasses", "au plus trois tasses", M, None, 3, None),
    ("fr", "tasses", "trois tasses ou plus", L, 3, None, None),
    ("fr", "tasses", "entre deux et quatre tasses", R, 2, 4, None),
    ("zh", "杯子", "三个杯子", E, 3, 3, None),
    ("zh", "杯子", "至少三个杯子", L, 3, None, None),
    ("zh", "杯子", "最多3个杯子", M, None, 3, None),
    ("zh", "杯子", "两到四个杯子", R, 2, 4, None),
    ("zh", "杯子", "减少两个杯子", ClaimKind.FEWER, None, None, 2),
    ("ja", "カップ", "カップを三つ", E, 3, 3, None),
    ("ja", "カップ", "カップを3つ以上", L, 3, None, None),
    ("ja", "カップ", "カップは最大三つ", M, None, 3, None),
    ("ja", "カップ", "カップを二つから四つ", R, 2, 4, None),
    ("ja", "カップ", "カップをふたつ", E, 2, 2, None),
    ("ko", "컵", "컵 세 개", E, 3, 3, None),
    ("ko", "컵", "컵 세 개 이상", L, 3, None, None),
    ("ko", "컵", "컵 세 개 이하", M, None, 3, None),
    ("ko", "컵", "컵 두 개에서 네 개", R, 2, 4, None),
    ("th", "แก้ว", "แก้วสามใบ", E, 3, 3, None),
    ("th", "แก้ว", "แก้วอย่างน้อยสามใบ", L, 3, None, None),
    ("th", "แก้ว", "แก้วไม่เกินสามใบ", M, None, 3, None),
    ("th", "แก้ว", "แก้วสองถึงสี่ใบ", R, 2, 4, None),
]


def test_the_claim_languages_cover_the_brief() -> None:
    assert set(CLAIM_LANGUAGES) == {
        "en", "vi", "id", "ru", "de", "es", "pt", "it", "fr", "zh", "ja", "ko", "th",
    }  # fmt: skip
    assert {row[0] for row in _CLAIMS} == set(CLAIM_LANGUAGES)


@pytest.mark.parametrize(("code", "entity", "text", "kind", "low", "high", "amount"), _CLAIMS)
def test_a_closed_phrase_reads_as_its_form_and_numbers(
    code: str,
    entity: str,
    text: str,
    kind: ClaimKind,
    low: int | None,
    high: int | None,
    amount: int | None,
) -> None:
    assert read_claim(text, [entity]) == CountClaim(kind, low, high, amount), code


@pytest.mark.parametrize(("code", "entity", "text", "kind", "low", "high", "amount"), _CLAIMS)
def test_a_claim_needs_the_bound_entity_and_nothing_else(
    code: str,
    entity: str,
    text: str,
    kind: ClaimKind,
    low: int | None,
    high: int | None,
    amount: int | None,
) -> None:
    # I3: unbound, bound to another entity, an extra word or a second numeral never read.
    assert read_claim(text, []) is None, code
    assert read_claim(text, ["unrelated noun"]) is None, code
    assert read_claim(text, [entity + "x"]) is None, code
    assert read_claim(text + " beside the lamp", [entity]) is None, code
    assert read_claim(text + " 7", [entity]) is None, code
    assert read_claim("not " + text, [entity]) is None, code


@pytest.mark.parametrize(
    ("text", "entities"),
    [
        # Comparisons and forms the grammar does not list fail closed.
        ("more than three mugs", ["mugs"]),
        ("fewer than three mugs", ["mugs"]),
        ("at least three red mugs", ["mugs"]),
        ("at least three mugs and two cups", ["mugs", "cups"]),
        ("three or four mugs", ["mugs"]),
        ("no mugs", ["mugs"]),
        ("at least mugs", ["mugs"]),
        ("mindestens Tassen", ["Tassen"]),
        ("at least", ["mugs"]),
        ("", ["mugs"]),
        # An entity that cites a number is never a bound noun.
        ("at least three 3 mugs", ["3 mugs"]),
        ("at least three mugs", ["three mugs"]),
        # Unsupported language: stays unread.
        ("minstens drie bekers", ["bekers"]),
        ("co najmniej trzy kubki", ["kubki"]),
        # Out of range or unreadable numerals.
        (f"at least {COUNT_VALUE_MAX + 1} mugs", ["mugs"]),
        ("at least one hundred thousand mugs", ["mugs"]),
        ("between 4 and 2 mugs", ["mugs"]),
        # Russian oblique forms are not read (the entity text must also match exactly).
        ("не менее трех кружек", ["кружек"]),
    ],
)
def test_forms_outside_the_grammar_read_nothing(text: str, entities: list[str]) -> None:
    assert read_claim(text, entities) is None


@pytest.mark.parametrize("text", ["at least two mugs", "AT LEAST TWO MUGS", " At least two mugs. "])
def test_case_and_end_punctuation_do_not_change_the_reading(text: str) -> None:
    assert read_claim(text, ["Mugs"]) == CountClaim(ClaimKind.AT_LEAST, 2)


# Test-only: the lead word of "at least" / "at most" per spaced language and a plural noun.
_LEADS = {
    "vi": ("ít nhất", "tối đa", "cốc"),
    "id": ("minimal", "maksimal", "cangkir"),
    "ru": ("минимум", "максимум", "кружки"),
    "de": ("mindestens", "höchstens", "Tassen"),
    "es": ("al menos", "como máximo", "tazas"),
    "pt": ("pelo menos", "no máximo", "xícaras"),
    "it": ("almeno", "al massimo", "tazze"),
    "fr": ("au moins", "au plus", "tasses"),
}
_SKIPPED_ARTICLES = {"pt": {1}, "fr": {1}, "de": {11}, "es": {11}}


@pytest.mark.parametrize("code", sorted(_LEADS))
@given(data=st.data())
def test_property_every_number_in_a_lenient_claim_reads_back_and_admits_exactly(
    code: str, data: st.DataObject
) -> None:
    low_lead, high_lead, entity = _LEADS[code]
    number = data.draw(st.sampled_from(RANGES[code]))
    if number in _SKIPPED_ARTICLES.get(code, ()):
        return
    spelling = data.draw(st.sampled_from(SPELLERS[code](number)))
    observed = data.draw(st.integers(min_value=0, max_value=COUNT_VALUE_MAX))
    least = read_claim(f"{low_lead} {spelling} {entity}", [entity])
    most = read_claim(f"{high_lead} {spelling} {entity}", [entity])
    assert least == CountClaim(ClaimKind.AT_LEAST, number)
    assert most == CountClaim(ClaimKind.AT_MOST, None, number)
    assert least.admits(observed) is (observed >= number)
    assert most.admits(observed) is (observed <= number)


def test_claim_apis() -> None:
    assert CountClaim(ClaimKind.EXACT, 3, 3).admits(3) is True
    assert CountClaim(ClaimKind.EXACT, 3, 3).admits(4) is False
    assert CountClaim(ClaimKind.RANGE, 2, 4).admits(1) is False
    assert CountClaim(ClaimKind.RANGE, 2, 4).admits(4) is True
    assert CountClaim(ClaimKind.MORE, amount=2).admits(2) is None
    assert CountClaim(ClaimKind.MORE, amount=2).target(3) == 5
    assert CountClaim(ClaimKind.FEWER, amount=2).target(3) == 1
    assert CountClaim(ClaimKind.FEWER, amount=4).target(3) is None
    assert CountClaim(ClaimKind.MORE, amount=COUNT_VALUE_MAX).target(1) is None
    assert CountClaim(ClaimKind.AT_LEAST, 3).target(3) is None


# --- the status: the application compares, the reply can only refuse ------------------------


def _status(
    text: str,
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    entities: tuple[str, ...] = ("mugs",),
    answer: RequirementStatus = RequirementStatus.SATISFIED,
) -> RequirementStatus:
    observation = observe_count(text, bound, requested, observed, entities)
    return count_check_status(answer, text, observation, entities)


S, U = RequirementStatus.SATISFIED, RequirementStatus.UNVERIFIABLE


@pytest.mark.parametrize(
    ("text", "bound", "requested", "observed", "expected"),
    [
        # "at least 3" counted 5: the application read the bound and compares 5 >= 3.
        ("at least 3 mugs", CountBound.AT_LEAST, 3, 5, S),
        ("at least three mugs", CountBound.AT_LEAST, 3, 3, S),
        ("at least three mugs", CountBound.AT_LEAST, 3, 2, U),
        ("at most 3 mugs", CountBound.AT_MOST, 3, 1, S),
        ("at most 3 mugs", CountBound.AT_MOST, 3, 4, U),
        # The reply's form and number must be the application's reading (I1).
        ("at least 3 mugs", CountBound.EXACT, 3, 5, U),
        ("at least 3 mugs", CountBound.AT_MOST, 3, 5, U),
        ("at least 3 mugs", CountBound.AT_LEAST, 2, 5, U),
        ("at least 3 mugs", CountBound.AT_LEAST, 4, 5, U),
        ("at least 3 mugs", CountBound.UNQUANTIFIED, None, 5, U),
        ("at least 3 mugs", CountBound.AT_LEAST, None, 5, U),
        ("at least 3 mugs", CountBound.AT_LEAST, 3, None, U),
        # A range is reported by its low end as "at least" or its high end as "at most".
        ("between 2 and 4 mugs", CountBound.AT_LEAST, 2, 3, S),
        ("between 2 and 4 mugs", CountBound.AT_MOST, 4, 3, S),
        ("between 2 and 4 mugs", CountBound.AT_LEAST, 2, 5, U),
        ("between 2 and 4 mugs", CountBound.AT_MOST, 4, 1, U),
        ("between 2 and 4 mugs", CountBound.EXACT, 3, 3, U),
        ("between 2 and 4 mugs", CountBound.AT_LEAST, 3, 3, U),
        # The same forms in other languages.
        ("mindestens drei Becher", CountBound.AT_LEAST, 3, 5, S),
        ("ít nhất ba cái cốc", CountBound.AT_LEAST, 3, 5, S),
        ("至少三个杯子", CountBound.AT_LEAST, 3, 5, S),
        # Relative forms never stand: the verifier wire has no source count (R-REL).
        ("add two more mugs", CountBound.RELATIVE, 2, 2, U),
        ("thêm hai cái cốc", CountBound.RELATIVE, 2, 2, U),
        ("add two more mugs", CountBound.EXACT, 2, 2, U),
    ],
)
def test_lenient_forms_stand_only_on_the_application_comparison(
    text: str,
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    expected: RequirementStatus,
) -> None:
    entities = {
        "mindestens drei Becher": ("Becher",),
        "ít nhất ba cái cốc": ("cốc",),
        "至少三个杯子": ("杯子",),
        "thêm hai cái cốc": ("cốc",),
    }.get(text, ("mugs",))
    assert _status(text, bound, requested, observed, entities) is expected


@pytest.mark.parametrize(
    ("text", "bound", "requested", "observed", "entities"),
    [
        ("at least 3 mugs", CountBound.AT_LEAST, 3, 5, ()),
        ("at least 3 mugs", CountBound.AT_LEAST, 3, 5, ("cups",)),
        ("at least 3 mugs", CountBound.AT_LEAST, 3, 5, ("3 mugs",)),
        ("at least 3 mugs on the shelf", CountBound.AT_LEAST, 3, 5, ("mugs",)),
        ("mindestens drei Becher", CountBound.AT_LEAST, 3, 5, ("mugs",)),
    ],
)
def test_an_unbound_or_mismatched_entity_keeps_the_strict_rule(
    text: str, bound: CountBound, requested: int, observed: int, entities: tuple[str, ...]
) -> None:
    # I3: only the recorded text of a bound entity lifts the strict rule, so the numeral 3
    # must equal the observed 5 and the status demotes.
    assert _status(text, bound, requested, observed, entities) is U


def test_the_reply_never_raises_a_status() -> None:
    for answer in (RequirementStatus.VIOLATED, RequirementStatus.UNVERIFIABLE):
        assert _status("at least 3 mugs", CountBound.AT_LEAST, 3, 5, answer=answer) is answer


@pytest.mark.parametrize(
    ("text", "bound", "requested", "entities", "typed"),
    [
        # A foreign word numeral types only with the application-read claim that the reply's
        # form and number equal (I1); the reply's form alone never types it.
        ("dos gatos", CountBound.EXACT, 2, ("gatos",), True),
        ("dos gatos", CountBound.EXACT, 2, (), False),
        ("dos gatos", CountBound.EXACT, 2, ("perros",), False),
        ("dos gatos", CountBound.AT_LEAST, 2, ("gatos",), False),
        ("dos gatos", CountBound.EXACT, 3, ("gatos",), False),
        ("al menos dos gatos", CountBound.AT_LEAST, 2, ("gatos",), True),
        ("al menos dos gatos", CountBound.EXACT, 2, ("gatos",), False),
        ("drei Katzen", CountBound.EXACT, 3, ("Katzen",), True),
        # English and digits keep typing from the existing readers.
        ("three mugs", CountBound.EXACT, 3, (), True),
        ("3 mugs", CountBound.EXACT, 3, (), True),
    ],
)
def test_typing_of_a_foreign_numeral_needs_the_application_claim(
    text: str, bound: CountBound, requested: int, entities: tuple[str, ...], typed: bool
) -> None:
    assert is_typed(text, bound, requested, entities) is typed
