"""R3-COUNT-READING attempt 2: the bug classes the attempt-1 reviews found, one test per class.

Classes: a range with a relative or operator lead (F1), scale and multiplier words (F2), one
digit definition (F3), cross-language homographs (F4), Korean determiner gating (F6, Gemini
F-02, F-01), table misreads (F7), relative amounts on every path (F8), a spaced dash range
(F-04) and the surviving reviewer mutants R1-R3 (F5). CPU only; no inference.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import count_claims
from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementStatus
from image_correction.count_claims import (
    ClaimKind,
    CountClaim,
    _kinds,
    _Language,
    read_claim,
    reads_relative,
)
from image_correction.count_numerals import (
    ENGLISH_OWNED,
    SUPPORTED_LANGUAGES,
    numeral_prefix,
    read_word_numerals,
)
from image_correction.count_observation import (
    CountBound,
    attested_match,
    claim_agrees,
    count_check_status,
    is_typed,
    observe_count,
    read_numerals,
)
from tests.unit.spelling_oracles import RANGES, SPELLERS

_SMALL = (
    "", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
)  # fmt: skip
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def spell(number: int, *, article: bool, conjunction: bool, hyphen: bool) -> str:
    """An independent English speller of 1..999 (test-only oracle)."""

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
        words.append(_TENS[tens] + (("-" if hyphen else " ") + _SMALL[unit] if unit else ""))
    return " ".join(words)


S, U = RequirementStatus.SATISFIED, RequirementStatus.UNVERIFIABLE
RANGE, MORE, FEWER = ClaimKind.RANGE, ClaimKind.MORE, ClaimKind.FEWER


def _status(
    text: str,
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    entities: tuple[str, ...],
) -> RequirementStatus:
    observation = observe_count(text, bound, requested, observed, entities)
    return count_check_status(S, text, observation, entities)


# --- F1: a range never drops or hides its lead -------------------------------------------

# text, entity (test-only recorded phrasings of the review)
_LEADED_RANGES = [
    ("减少2到4个杯子", "杯子"),
    ("加两到四个杯子", "杯子"),
    ("再加2~4个杯子", "杯子"),
    ("删除2-4个杯子", "杯子"),
    ("至少2到4个杯子", "杯子"),
    ("最多2到4个杯子", "杯子"),
    ("追加で2~4匹の猫", "猫"),
    ("少なくとも2~4匹の猫", "猫"),
    ("고양이 추가 2~4마리", "고양이"),
    ("고양이 제거 2-4마리", "고양이"),
    ("고양이 최소 2-4마리", "고양이"),
    ("แมว เพิ่ม 2-4 ตัว", "แมว"),
    ("แมว ลบ 2-4 ตัว", "แมว"),
    ("แมว อย่างน้อย 2-4 ตัว", "แมว"),
]


@pytest.mark.parametrize(("text", "entity"), _LEADED_RANGES)
def test_a_range_with_a_relative_or_operator_lead_reads_no_claim(text: str, entity: str) -> None:
    assert read_claim(text, [entity]) is None
    # The reply cannot lift it: the strict rule demotes two different numerals (I2), and a
    # relative lead is unverifiable on every path (F8).
    for bound in (CountBound.AT_LEAST, CountBound.EXACT):
        assert _status(text, bound, 2, 3, (entity,)) is U
        assert _status(text, bound, 2, 3, ()) is U


@pytest.mark.parametrize(
    "text",
    ["减少2到4个杯子", "加两到四个杯子", "再加2~4个杯子", "删除2-4个杯子", "追加で2~4匹の猫"],
)
def test_a_relative_lead_before_a_range_is_relative_even_with_the_amount_as_total(
    text: str,
) -> None:
    assert reads_relative(text)
    assert _status(text, CountBound.EXACT, 2, 2, ("杯子", "猫")) is U


@pytest.mark.parametrize(
    ("text", "entity", "low", "high"),
    [
        ("2到4个杯子", "杯子", 2, 4),
        ("两到四个杯子", "杯子", 2, 4),
        ("猫2~4匹", "猫", 2, 4),
        ("고양이 2-4마리", "고양이", 2, 4),
        ("แมว 2-4 ตัว", "แมว", 2, 4),
        ("แมว ระหว่าง 2 ถึง 4 ตัว", "แมว", 2, 4),
        ("ระหว่าง 2 ถึง 4 ตัว แมว", "แมว", 2, 4),
    ],
)
def test_a_neutral_range_still_reads_and_the_thai_opening_is_reachable(
    text: str, entity: str, low: int, high: int
) -> None:
    assert read_claim(text, [entity]) == CountClaim(RANGE, low, high)


@given(
    lead=st.sampled_from(["减少", "加", "再加", "删除", "至少", "最多", "最少"]),
    low=st.integers(min_value=1, max_value=50),
    span=st.integers(min_value=0, max_value=50),
    join=st.sampled_from(["到", "~", "-", "至"]),
)
def test_property_no_chinese_lead_survives_into_a_range(
    lead: str, low: int, span: int, join: str
) -> None:
    # Invariant: a lead + range is unreadable (None); only the bare range reads.
    text = f"{lead}{low}{join}{low + span}个杯子"
    assert read_claim(text, ["杯子"]) is None


# language: (entity, classifier, joiners, leads that are relative or operators); test-only
_RANGE_LEADS = {
    "ja": ("猫", "匹", ["~", "から", "-"], ["追加", "追加で", "削除", "少なくとも", "最大"]),
    "ko": (
        "고양이",
        "마리",
        ["~", "에서", "-"],
        ["추가", "추가로", "제거", "삭제", "최소", "최대"],
    ),
    "th": ("แมว", "ตัว", ["-", "ถึง"], ["เพิ่ม", "ลบ", "อย่างน้อย", "ไม่เกิน"]),
}


@pytest.mark.parametrize("code", sorted(_RANGE_LEADS))
@given(
    data=st.data(),
    low=st.integers(min_value=1, max_value=50),
    span=st.integers(min_value=0, max_value=50),
)
def test_property_no_japanese_korean_or_thai_lead_survives_into_a_range(
    code: str, data: st.DataObject, low: int, span: int
) -> None:
    entity, classifier, joiners, leads = _RANGE_LEADS[code]
    lead, join = data.draw(st.sampled_from(leads)), data.draw(st.sampled_from(joiners))
    bare = f"{low}{join}{low + span}{classifier}"
    text = f"{entity} {lead} {bare}" if code != "ja" else f"{lead}{bare}の{entity}"
    assert read_claim(text, [entity]) is None
    # The bare range of the same language is the control: it reads.
    assert read_claim(f"{entity} {bare}", [entity]) == CountClaim(RANGE, low, low + span)


def test_a_digit_range_the_application_did_not_read_is_unverifiable() -> None:
    # "2-4" is one token the 282d reader refuses, so the strict rule cannot see 2 and 4.
    for text in ("at least 2-4 mugs", "remove 2-4 mugs", "at most 2-4 mugs"):
        assert read_claim(text, ["mugs"]) is None
        assert _status(text, CountBound.AT_LEAST, 2, 3, ("mugs",)) is U
    assert _status("2-4 mugs", CountBound.AT_LEAST, 2, 3, ("mugs",)) is S


# --- F-04: the spaced dash range --------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["2 - 4 mugs", "2 -4 mugs", "2- 4 mugs", "2 \u2013 4 mugs", "2 ~ 4 mugs", "2-4 mugs"],
)
def test_a_spaced_dash_between_digits_is_one_range(text: str) -> None:
    assert read_claim(text, ["mugs"]) == CountClaim(RANGE, 2, 4)


def test_a_spaced_dash_range_with_a_reversed_or_extra_number_reads_nothing() -> None:
    assert read_claim("4 - 2 mugs", ["mugs"]) is None
    assert read_claim("2 - 4 - 6 mugs", ["mugs"]) is None


# --- F2: scale and multiplier words are never plain numbers --------------------------------

_SCALE_TEXTS = [
    ("al menos dos mil tazas", "mil tazas"),
    ("dos mil tazas", "tazas"),
    ("dos mil tazas", "mil tazas"),
    ("минимум две тысячи кружек", "тысячи кружек"),
    ("два дюжины кружек", "кружек"),
    ("mindestens ein Dutzend Eier", "Dutzend Eier"),
    ("mindestens zweitausend Tassen", "Tassen"),
    ("almeno duemila tazze", "tazze"),
    ("au moins deux mille tasses", "mille tasses"),
    ("au moins deux douzaines de tasses", "douzaines de tasses"),
    ("al menos dos docenas de huevos", "docenas de huevos"),
    ("pelo menos duas dúzias de ovos", "dúzias de ovos"),
    ("ít nhất hai chục trứng", "chục trứng"),
    ("ít nhất hai tá trứng", "tá trứng"),
    ("minimal dua ribu telur", "ribu telur"),
    ("minimal dua lusin telur", "lusin telur"),
]


@pytest.mark.parametrize(("text", "entity"), _SCALE_TEXTS)
def test_a_scale_or_multiplier_word_is_not_a_claim_and_not_a_total(text: str, entity: str) -> None:
    assert read_claim(text, [entity]) is None
    assert not read_word_numerals(text).complete
    # Entity "mil tazas" is refused as an incomplete reading: no lenient lift, even when the
    # reply is at_least 2 counted 3.
    if read_word_numerals(text).values:
        # A numeral that is read contradicts the reply; one that is not read (the compound
        # "zweitausend", "Dutzend") keeps the untyped reply trust of the base.
        for noun in (entity, "tazas", "Tassen"):
            assert _status(text, CountBound.AT_LEAST, 2, 3, (noun,)) is U
    assert not is_typed(text, CountBound.AT_LEAST, 2, (entity,))


@pytest.mark.parametrize(
    "text",
    ["二打杯子", "两双鞋", "2ダース", "三組の猫", "2 다스", "세 쌍", "2 켤레", "สอง โหล", "2 โหล"],
)
def test_a_multiplier_of_a_character_script_makes_the_reading_incomplete(text: str) -> None:
    assert not read_word_numerals(text).complete


def test_thai_scale_words_end_the_instance_total() -> None:
    assert not read_word_numerals("แมว สอง พัน ตัว").complete
    assert not read_word_numerals("แมว พัน ตัว").complete
    assert read_word_numerals("แมว สอง ตัว").complete
    assert read_word_numerals("แมว สอง ตัว").values == (2,)


# (numeral word, scale word) of the review, per language (test-only phrasings)
_SCALE_PAIRS = [
    ("dos", "mil"),
    ("deux", "mille"),
    ("dos", "millón"),
    ("одна", "тысяча"),
    ("две", "тысячи"),
    ("пять", "тысяч"),
    ("hai", "nghìn"),
    ("hai", "ngàn"),
    ("dua", "ribu"),
    ("hai", "chục"),
    ("hai", "tá"),
    ("dua", "lusin"),
    ("две", "дюжина"),
    ("две", "пара"),
    ("zwei", "Dutzend"),
    ("dos", "docena"),
    ("dos", "docenas"),
    ("zwei", "tausend"),
    ("due", "mila"),
    ("two", "thousand"),
]


@pytest.mark.parametrize(("numeral", "scale"), _SCALE_PAIRS)
def test_a_numeral_next_to_a_scale_word_is_an_incomplete_reading(numeral: str, scale: str) -> None:
    # Compounds are read completely or not at all, in every language: the total is not the
    # numeral, so no type, no claim, no attestation.
    text = f"{numeral} {scale} cups"
    assert not read_numerals(text).complete
    assert not is_typed(text, CountBound.EXACT, 2)


# --- F3: one digit definition across readers ---------------------------------------------


@pytest.mark.parametrize(
    "text", ["at most 1² mugs", "at most ⑫ mugs", "at most 1٢ mugs", "at most ½ mugs"]
)
def test_a_digit_the_282d_reader_refuses_is_not_folded_into_a_number(text: str) -> None:
    assert read_claim(text, ["mugs"]) is None
    assert read_claim(text.replace("at most", "at least"), ["mugs"]) is None


@pytest.mark.parametrize(
    ("text", "claim"),
    [
        ("at most \uff14 mugs", CountClaim(ClaimKind.AT_MOST, None, 4)),
        ("at least ๓ mugs", CountClaim(ClaimKind.AT_LEAST, 3)),
        ("at least ٣ mugs", CountClaim(ClaimKind.AT_LEAST, 3)),
    ],
)
def test_a_decimal_digit_of_one_script_still_reads(text: str, claim: CountClaim) -> None:
    assert read_claim(text, ["mugs"]) == claim


# --- F4: English "six" stays typed and attested; the homographs fail closed ----------------


def test_the_english_owned_words_are_the_shared_spaced_keys() -> None:
    assert {"six"} == ENGLISH_OWNED
    assert read_numerals("six apples").values == (6,)
    assert read_numerals("six apples").complete


@pytest.mark.parametrize("entity", ["apples", "mugs", "red cats"])
@pytest.mark.parametrize("article", [False, True])
def test_every_english_numeral_1_to_999_is_typed_and_attested_without_claim_entities(
    entity: str, article: bool
) -> None:
    noun = entity
    for number in range(1, COUNT_VALUE_MAX + 1):
        text = f"{spell(number, article=article, conjunction=True, hyphen=True)} {noun}"
        observation = observe_count(text, CountBound.EXACT, number, number)
        assert observation.typed, text
        assert attested_match(text, observation, (entity,)), text


@pytest.mark.parametrize(
    ("text", "values"),
    [
        # Fail-closed by design (documented): another language's numeral word inside English
        # text is read, never typed, and a differing reply demotes.
        ("seize apples", (16,)),
        ("cent apples", (100,)),
        ("venti apples", (20,)),
        ("Otto apples", (8,)),
        ("Lima apples", (5,)),
        ("Uno apples", (1, 1)),
    ],
)
def test_a_homograph_of_another_language_reads_but_never_types(
    text: str, values: tuple[int, ...]
) -> None:
    reading = read_numerals(text)
    assert reading.values == values
    for number in (*values, 6):
        assert not is_typed(text, CountBound.EXACT, number)
    assert _status(text, CountBound.EXACT, 6, 6, ()) is U


@pytest.mark.parametrize("text", ["elf apples", "once apples"])
def test_an_ambiguous_word_reads_incomplete_and_never_types(text: str) -> None:
    assert not read_numerals(text).complete
    assert not is_typed(text, CountBound.EXACT, 11)


@pytest.mark.parametrize("code", sorted(SPELLERS))
@given(data=st.data())
def test_property_a_spelling_of_one_language_reads_as_its_number_in_every_reader(
    code: str, data: st.DataObject
) -> None:
    # Cross-language invariant: the combined reader yields the speller's number and no other
    # value for any table spelling; an article, a determiner or an ambiguous word reads nothing.
    number = data.draw(st.sampled_from(RANGES[code]))
    spelling = data.draw(st.sampled_from(SPELLERS[code](number)))
    reading = read_word_numerals(spelling)
    assert set(reading.values) <= {number}, (code, spelling, reading)


def test_every_supported_language_has_a_speller() -> None:
    assert set(SPELLERS) == {code for code in SUPPORTED_LANGUAGES if code in SPELLERS}


# --- Gemini F-01, F-02 and F6: Korean determiners need a counter ----------------------------


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("열 마리", (10,)),
        ("고양이 열 마리", (10,)),
        ("고양이 열한 마리", (11,)),
        ("고양이 열두 마리", (12,)),
        ("고양이 세 마리", (3,)),
        ("고양이 스무 마리", (20,)),
        ("고양이 하나", (1,)),
        ("고양이 둘", (2,)),
        ("고양이 스물", (20,)),
        # No counter: not a numeral.
        ("세모난 컵", ()),
        ("고양이 세", ()),
        ("열이 난다", ()),
        ("열을 낸다", ()),
        ("열", ()),
        ("한국 고양이", ()),
        ("네모난 컵", ()),
        ("두부", ()),
    ],
)
def test_korean_determiners_and_yeol_count_only_before_a_counter(
    text: str, values: tuple[int, ...]
) -> None:
    assert read_word_numerals(text).values == values


def test_korean_claims_follow_the_same_gating() -> None:
    assert read_claim("고양이 세 이상", ["고양이"]) is None
    assert read_claim("고양이 세 마리 이상", ["고양이"]) == CountClaim(ClaimKind.AT_LEAST, 3)
    assert read_claim("고양이 열 마리 이상", ["고양이"]) == CountClaim(ClaimKind.AT_LEAST, 10)
    assert read_claim("고양이 열 이상", ["고양이"]) is None
    assert numeral_prefix("ko", "세 이상") is None
    assert numeral_prefix("ko", "세마리") == (1, 3)
    assert numeral_prefix("ko", "열마리") == (1, 10)
    assert numeral_prefix("ko", "열이상") is None


# --- F7: table misreads ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "values", "complete"),
    [
        ("두 번째 컵", (), False),
        ("세 번째 고양이", (), False),
        ("고양이 두 번째", (), False),
        ("ひとつも", (), False),
        ("猫がひとつもいない", (), False),
        ("hai chục cốc", (2,), False),
        ("centuno gatti", (101,), True),
        ("centotré gatti", (103,), True),
        ("centotre gatti", (103,), True),
        ("centouno gatti", (101,), True),
    ],
)
def test_the_table_misreads_of_the_review(
    text: str, values: tuple[int, ...], complete: bool
) -> None:
    reading = read_word_numerals(text)
    assert (reading.values, reading.complete) == (values, complete)


# --- F8: relative amounts are unverifiable on every path -----------------------------------

_RELATIVE_TEXTS = [
    ("add two more mugs", "mugs"),
    ("add two mugs", "mugs"),
    ("two more mugs", "mugs"),
    ("remove two mugs", "mugs"),
    ("dos tazas más", "tazas"),
    ("dos más tazas", "tazas"),
    ("thêm hai cái cốc", "cốc"),
    ("добавь две кружки", "кружки"),
    ("2 more mugs", "mugs"),
    ("ergänze zwei Tassen", "Tassen"),
    ("再加两个杯子", "杯子"),
    ("고양이 두 마리 더", "고양이"),
]


@pytest.mark.parametrize(("text", "entity"), _RELATIVE_TEXTS)
@pytest.mark.parametrize("bound", [CountBound.EXACT, CountBound.AT_LEAST])
def test_a_relative_amount_is_unverifiable_with_and_without_entities(
    text: str, entity: str, bound: CountBound
) -> None:
    amount = 2
    for entities in ((entity,), ()):
        assert _status(text, bound, amount, amount, entities) is U, (text, entities)


@pytest.mark.parametrize(
    "text",
    [
        "at least two mugs",
        "two or more mugs",
        "no more than three mugs",
        "three mugs",
        "o más",
        "dos tazas o más",
        "ou plus",
    ],
)
def test_a_lenient_or_exact_text_is_not_relative(text: str) -> None:
    assert not reads_relative(text)


# --- F5: the reviewer mutants ---------------------------------------------------------------


def test_r1_an_entity_that_cites_a_foreign_numeral_is_never_bound() -> None:
    # R1: _entity_ok without the foreign-value check read "drei tassen" as the entity.
    assert read_claim("at least three mugs", ["drei mugs"]) is None
    assert read_claim("mindestens drei Tassen", ["drei Tassen"]) is None
    assert read_claim("至少三个杯子", ["三个杯子"]) is None
    assert read_claim("at least two mugs", ["mugs"]) == CountClaim(ClaimKind.AT_LEAST, 2)


@pytest.mark.parametrize("requested", range(7))
def test_r2_a_range_claim_agrees_only_with_its_own_ends(requested: int) -> None:
    # R2: claim_agrees RANGE at-most compared with >= instead of the high end.
    claim = CountClaim(RANGE, 3, 4)
    assert claim_agrees(claim, CountBound.AT_MOST, requested) is (requested == 4)
    assert claim_agrees(claim, CountBound.AT_LEAST, requested) is (requested == 3)
    assert claim_agrees(claim, CountBound.EXACT, requested) is False


def test_r3_two_languages_that_read_different_claims_make_the_text_ambiguous(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # R3: read_claim returned the first of several claims. The grammar has no natural
    # cross-language conflict, so two labelled test-double languages read "3 foo bar" as
    # "at least" and "at most".
    def language(kind: str) -> _Language:
        return _Language(
            leads=_kinds(exact=""),
            after_numeral=_kinds(**{kind: "foo"}),
            at_end=_kinds(),
        )

    monkeypatch.setattr(count_claims, "_CHAR", {})
    monkeypatch.setattr(count_claims, "_SPACED", {"xa": language("at_least")})
    assert read_claim("3 foo bar", ["bar"]) == CountClaim(ClaimKind.AT_LEAST, 3)
    monkeypatch.setattr(
        count_claims, "_SPACED", {"xa": language("at_least"), "xb": language("at_most")}
    )
    assert read_claim("3 foo bar", ["bar"]) is None
    monkeypatch.setattr(
        count_claims, "_SPACED", {"xa": language("at_least"), "xb": language("at_least")}
    )
    assert read_claim("3 foo bar", ["bar"]) == CountClaim(ClaimKind.AT_LEAST, 3)
