"""The sam route's concept copy guard (rule ``entity_copy_v2``; PM fix, R-256).

Fail-closed allowlist invariant under test: a converted English concept is sent to SAM only
when it is not a copy of the claim's own words (casefolded, accents stripped, within the
profile's edit distance) for a claim that cannot be English; for a claim that may be English
a copy keeps its counts, but its 0 never attests absence. The same rule holds in the
runner, the report validator and the production reading (sam route and agreement member).

CPU only: SAM and the VLM are labelled doubles; nothing here is live evidence.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import label
from hypothesis import assume, given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_sam_count_route import (
    TAGS,
    TASSES,
    ScriptedConcepts,
    ScriptedSam,
    concept,
    registered,
    run_sam,
    runtime,
    sam_document,
    words_case,
)

from image_correction.audit_plan import RequirementStatus
from image_correction.count_qualification import (
    CountQualificationReport,
    copy_guard_distance,
    route_identity,
    sam_count_identity,
)
from image_correction.sam_count_route import (
    concept_copies_entity,
    edit_distance,
    fold_letters,
)
from image_correction.sam_count_route import concept_untranslated as _concept_untranslated
from image_correction.sam_count_route import guarded_counts as _guarded_counts
from image_correction.vlm_selection import identity_digest

# Test-only default: the committed profiles' ``sam.verbatim_languages``; the override test below
# passes another set to the real functions.
EN_ONLY = frozenset({"en"})


def concept_untranslated(
    phrase: str,
    entity: str,
    languages: frozenset[str],
    max_distance: int | None,
    verbatim_languages: frozenset[str] = EN_ONLY,
) -> bool:
    return _concept_untranslated(phrase, entity, languages, max_distance, verbatim_languages)


def guarded_counts(*counts: int | None, **fields: Any) -> tuple[int | None, int | None]:
    return _guarded_counts(*counts, **({"verbatim_languages": EN_ONLY} | fields))  # type: ignore[arg-type]


def test_the_guard_follows_the_profiles_verbatim_languages_not_the_english_tag() -> None:
    # A French claim is guarded when only English is verbatim, and unguarded (its text is its own
    # concept) when the profile lists French; a claim that mentions "en" is not special.
    french = frozenset({"fr"})
    assert _concept_untranslated("tasses", TASSES, french, 0, EN_ONLY)
    assert not _concept_untranslated("tasses", TASSES, french, 0, frozenset({"fr"}))
    assert _concept_untranslated("tasses", TASSES, frozenset({"en"}), 0, frozenset({"fr"}))
    assert not _concept_untranslated("tasses", TASSES, french, None, EN_ONLY)
    assert _guarded_counts(
        3,
        0,
        phrase="tasses",
        concept_source="vlm_english_v1",
        entity=TASSES,
        languages=french,
        max_distance=0,
        verbatim_languages=EN_ONLY,
    ) == (None, None)
    assert _guarded_counts(
        3,
        0,
        phrase="tasses",
        concept_source="vlm_english_v1",
        entity=TASSES,
        languages=french,
        max_distance=0,
        verbatim_languages=frozenset({"fr"}),
    ) == (3, None)


# --- the six phrases of the research note, and a correct English phrase ----------------------

UNTRANSLATED = [
    # (ENTITY text, claim, the VLM's phrase, the planner's language tag of the claim).
    ("coches", "tres coches", "coche", "es"),
    ("bougies", "trois bougies", "bougies", "fr"),
    ("huevos", "tres huevos", "huevos", "es"),
    ("xe", "ba xe", "xe", "vi"),
    (TASSES, "trois tasses", "tassels", "fr"),
    ("cốc", "ba cốc", "coc", "vi"),  # Vietnamese "cup": accents stripped before comparing
]


@pytest.mark.parametrize(("entity", "claim", "phrase", "tag"), UNTRANSLATED)
def test_an_untranslated_copy_is_refused_and_never_counted(
    entity: str, claim: str, phrase: str, tag: str
) -> None:
    languages = frozenset({tag})
    assert "en" not in languages
    record = concept(ScriptedConcepts({entity: phrase}), entity, languages)
    assert (record.phrase, record.refusal) == (None, "sam_concept_untranslated")
    assert record.response_sha256 == "e" * 64  # the reply is bound, its phrase is not used
    assert guarded_counts(
        3,
        0,
        phrase=phrase,
        concept_source="vlm_english_v1",
        entity=entity,
        languages=languages,
        max_distance=1,
    ) == (None, None)


def test_a_wrong_translation_that_is_no_copy_is_the_guards_residual() -> None:
    # German "Kerzen" (candles) read as "light bulb": no copy, so the guard cannot see it.
    record = concept(ScriptedConcepts({"Kerzen": "light bulb"}), "Kerzen", frozenset({"de"}))
    assert (record.phrase, record.refusal) == ("light bulb", None)


@pytest.mark.parametrize(
    ("entity", "languages", "phrase"),
    [
        ("coches", frozenset({"es", "pt"}), "cars"),
        ("bougies", frozenset({"fr"}), "candles"),
        (TASSES, frozenset({"fr"}), "cups"),
        ("Kerzen", frozenset({"de"}), "candles"),
        ("cốc", frozenset({"vi"}), "cups"),
    ],
)
def test_a_correct_english_phrase_still_counts(
    entity: str, languages: frozenset[str], phrase: str
) -> None:
    record = concept(ScriptedConcepts({entity: phrase}), entity, languages)
    assert (record.phrase, record.refusal) == (phrase, None)
    for counts in ((0, 2), (3, 2)):
        assert (
            guarded_counts(
                *counts,
                phrase=phrase,
                concept_source="vlm_english_v1",
                entity=entity,
                languages=languages,
                max_distance=1,
            )
            == counts
        )


def test_a_copy_for_a_claim_that_may_be_english_never_attests_absence() -> None:
    # The claim may be read in English (``en`` among its tags): "bougies" may be English.
    common: dict[str, Any] = {
        "phrase": "bougies",
        "concept_source": "vlm_english_v1",
        "entity": "bougies",
        "languages": frozenset(TAGS),
        "max_distance": 1,
    }
    record = concept(ScriptedConcepts({"bougies": "bougies"}), "bougies", frozenset(TAGS))
    assert record.phrase == "bougies"
    assert guarded_counts(0, 0, **common) == (None, None)
    assert guarded_counts(4, 0, **common) == (4, None)
    assert guarded_counts(4, 2, **common) == (4, 2)
    # Verbatim English is the claim's own word: no guard.
    assert guarded_counts(0, 0, **(common | {"concept_source": "verbatim_en"})) == (0, 0)


def test_no_guard_is_the_reading_of_a_route_qualified_before_it() -> None:
    record = concept(ScriptedConcepts({"huevos": "huevos"}), "huevos", frozenset({"es"}), None)
    assert (record.phrase, record.refusal) == ("huevos", None)
    assert guarded_counts(
        0,
        None,
        phrase="huevos",
        concept_source="vlm_english_v1",
        entity="huevos",
        languages=frozenset({"es"}),
        max_distance=None,
    ) == (0, None)


@pytest.mark.parametrize("distance", [-1, 1.0, True, None])
def test_the_distance_is_a_non_negative_integer(distance: Any) -> None:
    with pytest.raises(ValueError, match="non-negative integer"):
        concept_copies_entity("cups", "cups", distance)


def test_the_distance_is_the_profiles() -> None:
    # Distance 0 only refuses exact copies; distance 2 also two edits.
    assert not concept_untranslated("tassels", TASSES, frozenset({"fr"}), 0)
    assert concept_untranslated("tasses", TASSES, frozenset({"fr"}), 0)
    assert concept_untranslated("bogie", "bougies", frozenset({"fr"}), 2)
    assert not concept_untranslated("bogie", "bougies", frozenset({"fr"}), 1)
    # An edit keeps two letters of the shorter word: a two-letter word must be equal.
    assert not concept_copies_entity("red", "de", 1)
    assert not concept_copies_entity("cat", "ca", 5)
    assert concept_copies_entity("cat", "cap", 1)
    assert concept_copies_entity("red cups", "tasses rouges red", 1)
    # The joined phrase is compared too: a split copy is still a copy.
    assert concept_copies_entity("tas ses", TASSES, 0)


# --- Hypothesis: the edit-distance guard's invariants (decision 130) ---------------------------

WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyzéèàçốñ", min_size=1, max_size=12)


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


@given(WORD, WORD, WORD)
def test_edit_distance_is_a_metric(left: str, middle: str, right: str) -> None:
    assert edit_distance(left, right) == edit_distance(right, left)
    assert (edit_distance(left, right) == 0) == (left == right)
    assert edit_distance(left, right) <= edit_distance(left, middle) + edit_distance(middle, right)
    assert abs(len(left) - len(right)) <= edit_distance(left, right) <= max(len(left), len(right))


@given(WORD, st.integers(min_value=0, max_value=3))
def test_a_word_always_copies_itself_whatever_its_case_and_accents(
    word: str, distance: int
) -> None:
    assume(_plain(word).isalpha())
    assert concept_copies_entity(word, word, distance)
    assert concept_copies_entity(_plain(word).upper(), word, distance)


@given(WORD, WORD, st.integers(min_value=0, max_value=3))
def test_the_guard_is_monotonic_in_its_distance(phrase: str, entity: str, distance: int) -> None:
    if concept_copies_entity(phrase, entity, distance):
        assert concept_copies_entity(phrase, entity, distance + 1)


@given(WORD, st.integers(min_value=0, max_value=11), st.sampled_from("xyzq"))
def test_one_edit_of_a_long_word_is_a_copy_at_distance_one(
    word: str, position: int, letter: str
) -> None:
    plain = _plain(word)
    assume(plain.isalpha() and len(plain) >= 3)
    index = position % len(plain)
    for edited in (
        plain[:index] + letter + plain[index + 1 :],
        plain[:index] + plain[index + 1 :],
        plain[:index] + letter + plain[index:],
    ):
        assume(len(edited) >= 3)
        assert concept_copies_entity(edited, word, 1)


@given(
    WORD,
    WORD,
    st.frozensets(st.sampled_from(TAGS)),
    st.one_of(st.none(), st.integers(min_value=0, max_value=3)),
    st.one_of(st.none(), st.integers(min_value=0, max_value=5)),
    st.one_of(st.none(), st.integers(min_value=0, max_value=5)),
)
def test_the_guard_only_removes_counts_and_never_a_non_copys(
    phrase: str,
    entity: str,
    languages: frozenset[str],
    distance: int | None,
    candidate: int | None,
    source: int | None,
) -> None:
    after = guarded_counts(
        candidate,
        source,
        phrase=phrase,
        concept_source="vlm_english_v1",
        entity=entity,
        languages=languages,
        max_distance=distance,
    )
    for before, kept in zip((candidate, source), after, strict=True):
        assert kept in (before, None)
    if distance is None or not concept_copies_entity(phrase, entity, distance):
        assert after == (candidate, source)
        assert not concept_untranslated(phrase, entity, languages, distance)
    else:
        assert 0 not in after
        if "en" not in languages:
            assert after == (None, None)
    if "en" in languages:
        assert not concept_untranslated(phrase, entity, languages, distance)


# --- letters that NFKD does not decompose (rule revision entity_copy_v2; opus 2c review F1) ----

STROKE_AND_LIGATURE_COPIES = [
    # (phrase, ENTITY word): the spellings meet at distance 0 in both directions.
    ("do", "đồ"),  # Vietnamese d with stroke
    ("da", "đá"),
    ("ol", "øl"),  # Danish o with stroke
    ("i", "ı"),  # noqa: RUF001 (Turkish dotless i)
    ("oeufs", "œufs"),  # French ligature oe
    ("aeble", "æble"),  # Danish ligature ae
    ("strasse", "straße"),  # German sharp s (casefold)
    ("lodz", "łódź"),  # Polish l with stroke
    ("dorn", "ðorn"),  # Icelandic eth
    ("thing", "þing"),
    ("hat", "ħat"),
    ("ngoma", "ŋoma"),
]


@pytest.mark.parametrize(("plain", "word"), STROKE_AND_LIGATURE_COPIES)
def test_stroke_and_ligature_letters_meet_their_plain_spelling(plain: str, word: str) -> None:
    for distance in (0, 1, 2):
        assert concept_copies_entity(plain, word, distance)
        assert concept_copies_entity(word, plain, distance)
        assert concept_copies_entity(plain.upper(), word.upper(), distance)
    assert concept_untranslated(plain, word, frozenset({"vi"}), 0)
    assert not concept_untranslated(plain, word, frozenset({"en", "vi"}), 0)


def test_a_one_letter_difference_still_separates_after_folding() -> None:
    # The fold only makes spellings equal; it does not widen the distance.
    assert not concept_copies_entity("dog", "đồ", 0)
    assert concept_copies_entity("doll", "đồl", 1)
    assert not concept_copies_entity("cat", "đồ", 1)


_BARRED_OR_STROKED = re.compile(
    r"^LATIN (?:SMALL|CAPITAL) LETTER ([A-Z]) "
    r"(?:WITH (?:[A-Z]+ )*(?:STROKE|BAR)(?: AND [A-Z ]+)?|BAR)$"
)
# Blocks the rule revision covers: Latin through IPA extensions, phonetic extensions,
# Latin Extended Additional and Latin Extended-C.
_COVERED_BLOCKS = (
    range(0x0000, 0x02B0),
    range(0x1D00, 0x1DC0),
    range(0x1E00, 0x1F00),
    range(0x2C60, 0x2C80),
)
_PLAIN_BY_NAME = {
    "LATIN SMALL LETTER AE": "ae",
    "LATIN CAPITAL LETTER AE": "ae",
    "LATIN SMALL LIGATURE OE": "oe",
    "LATIN CAPITAL LIGATURE OE": "oe",
    "LATIN SMALL LETTER ETH": "d",
    "LATIN CAPITAL LETTER ETH": "d",
    "LATIN SMALL LETTER THORN": "th",
    "LATIN CAPITAL LETTER THORN": "th",
    "LATIN SMALL LETTER ENG": "ng",
    "LATIN CAPITAL LETTER ENG": "ng",
    "LATIN SMALL LETTER DOTLESS I": "i",
    "LATIN SMALL LETTER DOTLESS J": "j",
    "LATIN SMALL LETTER KRA": "k",
    "LATIN SMALL LETTER SHARP S": "ss",
    "LATIN CAPITAL LETTER SHARP S": "ss",
    "LATIN SMALL LETTER LONG S WITH DIAGONAL STROKE": "s",
    "LATIN SMALL LETTER LONG S WITH HIGH STROKE": "s",
}


def _expected_plain_by_name() -> dict[str, str]:
    expected: dict[str, str] = {}
    for block in _COVERED_BLOCKS:
        for code in block:
            name = unicodedata.name(chr(code), "")
            match = _BARRED_OR_STROKED.match(name)
            if match:
                expected[chr(code)] = match.group(1).lower()
            elif name in _PLAIN_BY_NAME:
                expected[chr(code)] = _PLAIN_BY_NAME[name]
    return expected


def test_every_stroked_barred_or_ligature_latin_letter_of_the_covered_blocks_folds() -> None:
    expected = _expected_plain_by_name()
    # Guard the scan itself: it must find the letters the review named.
    assert {"đ", "ø", "ł", "æ", "œ", "ı", "ß"} <= set(expected)  # noqa: RUF001
    wrong = {
        letter: (plain, fold_letters(letter))
        for letter, plain in expected.items()
        if fold_letters(letter) != plain
    }
    assert wrong == {}


@given(st.text(max_size=24))
def test_folding_is_idempotent_and_leaves_no_combining_mark(text: str) -> None:
    folded = fold_letters(text)
    assert fold_letters(folded) == folded
    assert not any(unicodedata.combining(char) for char in folded)


_PLAIN_OF = {
    "đ": "d",
    "ø": "o",
    "ł": "l",
    "æ": "ae",
    "œ": "oe",
    "ı": "i",  # noqa: RUF001
    "ß": "ss",
    "ð": "d",
    "þ": "th",
    "ħ": "h",
    "ŧ": "t",
    "ŋ": "ng",
}
SPECIAL_WORD = st.text(alphabet="abcdlnostéèđøłæœıßðþħŧŋ", min_size=1, max_size=10)  # noqa: RUF001


@given(SPECIAL_WORD, st.integers(min_value=0, max_value=3))
def test_a_word_copies_its_plain_letter_spelling_in_both_directions(
    word: str, distance: int
) -> None:
    plain = _plain("".join(_PLAIN_OF.get(char, char) for char in word))
    assume(plain.isalpha())
    assert concept_copies_entity(plain, word, distance)
    assert concept_copies_entity(word, plain, distance)
    assert concept_copies_entity(plain.upper(), word, distance)
    assert concept_copies_entity(plain, word.upper(), distance)


@given(SPECIAL_WORD, SPECIAL_WORD, st.integers(min_value=0, max_value=3))
def test_the_guard_decides_on_the_plain_spelling_alone(
    phrase: str, entity: str, distance: int
) -> None:
    spelled = {
        text: _plain("".join(_PLAIN_OF.get(char, char) for char in text))
        for text in (phrase, entity)
    }
    assume(all(plain.isalpha() for plain in spelled.values()))
    assert concept_copies_entity(phrase, entity, distance) == concept_copies_entity(
        spelled[phrase], spelled[entity], distance
    )


# --- the runner and the report ---------------------------------------------------------------


def french_words_case(index: int, entity: str = TASSES) -> dict[str, Any]:
    """French changes (7 -> 3): the case is tagged exactly ``fr`` (English excluded)."""

    case = words_case(index)
    claims = [label(f"supprime {number} {entity}", "relative", 7 - number) for number in (5, 4, 3)]
    case.update(language="fr", entity=entity, source_count=7, candidate_count=3, claims=claims)
    return case


def test_the_runner_refuses_an_untranslated_concept_before_sam(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [french_words_case(0)])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    sam = ScriptedSam(identity, {})
    report = run_sam(project_tmp, count_set, sam, ScriptedConcepts({TASSES: "tassels"}))
    assert sam.requests == [] and report.passed and report.summary.failed_calls == 0
    assert {row.status for row in report.rows} == {RequirementStatus.UNVERIFIABLE}
    assert {row.sam.concept_refusal for row in report.rows if row.sam} == {
        "sam_concept_untranslated"
    }
    assert report.route["sam"]["concept"]["copy_guard"] == {
        "rule": "entity_copy_v2",
        "max_distance": 1,
    }
    CountQualificationReport.model_validate_json(report.model_dump_json())


def _without_guard(document: dict[str, Any]) -> dict[str, Any]:
    document["route"]["sam"]["concept"].pop("copy_guard")
    document["route_sha256"] = identity_digest(document["route"])
    return document


def test_a_report_without_the_guard_cannot_hold_its_refusal(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [french_words_case(0)])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    report = run_sam(
        project_tmp, count_set, ScriptedSam(identity, {}), ScriptedConcepts({TASSES: "tasses"})
    )
    document = _without_guard(json.loads(report.model_dump_json()))
    with pytest.raises(ValidationError, match="route's reading"):
        CountQualificationReport.model_validate(document)


def test_a_copied_concept_of_a_digit_claim_is_unverifiable_and_bound(project_tmp: Path) -> None:
    # A case carries one language tag, so a claim "that may be English" is expressible only as a
    # planner tag set (function-level test above); a ``fr`` case that copies its entity is refused.
    case = words_case(0)
    case.update(
        language="fr",
        entity="bougies",
        claims=[label(f"{n} bougies", "total", n) for n in (2, 3, 4)],
    )
    count_set = registered(project_tmp, [case])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    truth = {
        count_set.cases[0].candidate_sha256: {"bougies": 0},
        count_set.cases[0].source_sha256: {"bougies": 0},
    }
    report = run_sam(
        project_tmp,
        count_set,
        ScriptedSam(identity, truth),
        ScriptedConcepts({"bougies": "bougies"}),
    )
    assert {row.status for row in report.rows} == {RequirementStatus.UNVERIFIABLE}
    assert all(
        row.sam
        and row.sam.candidate is None
        and row.sam.concept_refusal == "sam_concept_untranslated"
        for row in report.rows
    )
    # Without the guard the same stored 0 is a VIOLATED reading: the guarded rows do not load
    # under a route that names no guard, and an unguarded verdict does not load under one.
    with pytest.raises(ValidationError, match="route's reading"):
        CountQualificationReport.model_validate(
            _without_guard(json.loads(report.model_dump_json()))
        )
    document = json.loads(report.model_dump_json())
    document["rows"][0]["status"] = "violated"
    with pytest.raises(ValidationError):
        CountQualificationReport.model_validate(document)


@pytest.mark.parametrize(
    "guard",
    [
        {"rule": "entity_copy_v1", "max_distance": 1},
        {"rule": "entity_copy_v2", "max_distance": -1},
        {"rule": "entity_copy_v2", "max_distance": True},
        {"rule": "entity_copy_v2"},
        {"rule": "entity_copy_v2", "max_distance": 1, "extra": 0},
        [1],
    ],
)
def test_a_malformed_guard_identity_is_refused(guard: Any) -> None:
    route = route_identity(runtime(sam_document()))
    sam = json.loads(json.dumps(route["sam"]))
    assert copy_guard_distance(sam) == 1
    sam["concept"]["copy_guard"] = guard
    with pytest.raises(ValueError, match="copy guard"):
        copy_guard_distance(sam)
