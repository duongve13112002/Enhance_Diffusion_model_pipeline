"""R-239 harden: the index-head veto vocabulary, its language parity and its reach.

Invariant: whatever the ledger says, a waived number word is never admitted in name form
when an index head (any concept of ``generation_index_heads`` in any covered language,
singular or plural, accented or folded), image noun, weak noun or index marker sits within
the one reach of ``_head_scope``, or when a colon follows it. Every test here asserts the
deterministic veto (``number_in_name_position``) on a ledger that mislabels the span as one
ENTITY with no COUNT, the failure the supplementary review reproduced.
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import assume, event, given
from hypothesis import strategies as st

from image_correction.generation_index_heads import (
    COVERED_LANGUAGES,
    INDEX_CONCEPTS,
    SUBJECT_PREPOSITIONS,
    all_forms,
    german_transliteration,
    parse_forms,
)
from image_correction.generation_keyword_gate import (
    number_in_name_position,
    skeleton_text,
)
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import RequirementLedger
from tests.unit.test_generation_retrieval_attacks import Item, _prose, _set

# A capitalised cardinal of the gate's lists for each language ("Zwei", "Hai").
_NUMBERS = {
    "en": ("Two", "Three", "Eight", "Eleven"),
    "es": ("Dos", "Tres", "Ocho"),
    "de": ("Zwei", "Drei", "Acht"),
    "fr": ("Deux", "Trois", "Huit"),
    "it": ("Tre", "Otto", "Dieci"),
    "nl": ("Twee", "Drie", "Vijf"),
    "id": ("Dua", "Tiga", "Delapan"),
    "vi": ("Hai", "Tám", "Năm"),
}
# Plain words that follow or precede a head: no cue, no veto word, no number.
_MODIFIERS = {
    "en": ("Big", "Red", "Lovely"),
    "es": ("nuevo", "grande", "bonito"),
    "de": ("neu", "schön", "klein"),
    "fr": ("nouveau", "grand", "joli"),
    "it": ("nuovo", "grande", "bello"),
    "nl": ("nieuw", "groot", "mooi"),
    "id": ("baru", "besar", "bagus"),
    "vi": ("mới", "lớn", "đẹp"),
}
_CLOSERS = (",", ".", ";", "!", "?", ")", "]", "}", '"', "\N{RIGHT DOUBLE QUOTATION MARK}", "")
_CLOSER_CHARS = ',.;!?)]}"”'
_NAMES = ("Rocky", "Henry", "Toy Story", "Louis", "Formula")


def _requested(original: PromptEnvelope, ledger: RequirementLedger) -> list[str]:
    return [item.query for item in _set(original, ledger).keywords if item.status == "request"]


def _veto(text: str, phrase: str, number: str) -> bool:
    """The veto on ``text``, the whole text as the segment and ``phrase`` as the ENTITY."""

    start = text.index(phrase)
    end = start + len(phrase)
    return number_in_name_position(
        text, end - len(number), end, entity=(start, end), segment=(0, len(text))
    )


def test_every_concept_has_a_singular_and_plural_form_in_every_covered_language() -> None:
    assert COVERED_LANGUAGES == ("en", "es", "de", "fr", "it", "nl", "id", "vi")
    required = {
        "index",
        "part",
        "chapter",
        "episode",
        "season",
        "volume",
        "step",
        "option",
        "version",
        "size",
        "measure",
    }
    assert required <= set(INDEX_CONCEPTS)
    for concept, row in INDEX_CONCEPTS.items():
        assert set(row) == set(COVERED_LANGUAGES), concept
        for language in COVERED_LANGUAGES:
            singular, plural = parse_forms(row[language])
            assert singular and plural, (concept, language)
            assert all(form == form.strip() and form for form in (*singular, *plural))


def test_a_table_entry_without_a_plural_or_with_a_long_form_is_rejected() -> None:
    for bad in ("size", "size |", "| sizes", "a b c | d"):
        with pytest.raises(ValueError):
            parse_forms(bad)
    assert parse_forms("bab | =") == (("bab",), ("bab",))


@pytest.mark.parametrize("language", COVERED_LANGUAGES)
def test_every_listed_form_vetoes_its_number_as_written_and_folded(language: str) -> None:
    number = _NUMBERS[language][0]
    for form in all_forms(language):
        written = unicodedata.normalize("NFC", form).title()
        spellings = [written, form.lower()]
        if not any(character in form for character in "đ"):
            spellings.append(skeleton_text(form).title())
        if language == "de":
            spellings.append(german_transliteration(form).title())
        for spelling in spellings:
            if (
                language == "vi"
                and spelling != written
                and written.casefold() != spelling.casefold()
            ):
                # A marked Vietnamese head matches exactly (R-11): its folded spelling is a name.
                continue
            phrase = f"{spelling} {number}"
            assert not _veto(f"see {phrase}.", phrase, number), (language, phrase)


@pytest.mark.parametrize("language", COVERED_LANGUAGES)
def test_a_plain_name_with_the_same_number_stays_admitted(language: str) -> None:
    number = _NUMBERS[language][0]
    for name in _NAMES:
        phrase = f"{name} {number}"
        assert _veto(f"see {phrase}.", phrase, number), phrase


@pytest.mark.parametrize("name", ["Lan", "Phan", "Kiều", "Chương", "Thẻ"])
def test_a_marked_vietnamese_head_matches_exactly_so_a_name_with_its_skeleton_stays(
    name: str,
) -> None:
    # "lần" and "chương" are heads, "Lan" and "Chuong" are names (exact accents only).
    phrase = f"{name} Hai"
    expected = name in {"Lan", "Phan", "Kiều"}
    assert _veto(f"Vẽ {phrase}.", phrase, "Hai") is expected, phrase


@pytest.mark.parametrize(
    ("text", "phrase", "number"),
    [
        ("Draw Episode Two.", "Episode Two", "Two"),
        ("Draw Season Two.", "Season Two", "Two"),
        ("Shoes in Size Eight.", "Size Eight", "Eight"),
        ("Read Chapter Two.", "Chapter Two", "Two"),
        ("Read Part Two.", "Part Two", "Two"),
        ("Dibuja el Capítulo Dos.", "Capítulo Dos", "Dos"),
        ("Mira la Parte Dos.", "Parte Dos", "Dos"),
        ("Dessine le Chapitre Deux.", "Chapitre Deux", "Deux"),
        ("Zeichne Kapitel Zwei.", "Kapitel Zwei", "Zwei"),
        ("Betrachte Teil Zwei.", "Teil Zwei", "Zwei"),
        ("Disegna Capitolo Tre.", "Capitolo Tre", "Tre"),
        ("Teken Hoofdstuk Twee.", "Hoofdstuk Twee", "Twee"),
        ("Lihat Bab Dua.", "Bab Dua", "Dua"),
        ("Lihat Bagian Dua.", "Bagian Dua", "Dua"),
        ("Zapatos en Talla Ocho.", "Talla Ocho", "Ocho"),
        ("Taille Huit.", "Taille Huit", "Huit"),
        ("Größe Acht.", "Größe Acht", "Acht"),
        ("Groesse Acht.", "Groesse Acht", "Acht"),
        ("Taglia Otto.", "Taglia Otto", "Otto"),
        ("Maat Acht.", "Maat Acht", "Acht"),
        ("Ukuran Delapan.", "Ukuran Delapan", "Delapan"),
        ("Giày kích Tám.", "kích Tám", "Tám"),
    ],
)
def test_harden_f2_f3_the_reviewed_index_and_size_forms_are_vetoed(
    text: str, phrase: str, number: str
) -> None:
    assert not _veto(text, phrase, number)
    original, ledger = _prose(text, [("event", text.rstrip("."), None), ("entity", phrase, [])])
    assert _requested(original, ledger) == []


# F1: a colon after the number introduces the enumeration of the counted things.

_COUNT_NOUNS = (
    ("Dogs", "Two"),
    ("Cats", "Three"),
    ("Boxes", "Two"),
    ("Perros", "Dos"),
    ("Hunde", "Zwei"),
    ("Chiens", "Deux"),
    ("Cani", "Tre"),
    ("Honden", "Twee"),
    ("Anjing", "Dua"),
    ("Chó", "Hai"),
)


@pytest.mark.parametrize(("noun", "number"), _COUNT_NOUNS)
def test_harden_f1_a_colon_never_closes_a_name_form(noun: str, number: str) -> None:
    phrase = f"{noun} {number}"
    assert not _veto(f"see {phrase}: a retriever and a poodle.", phrase, number)
    original, ledger = _prose(
        f"See {phrase}: a retriever and a poodle.",
        [("event", f"See {phrase}: a retriever and a poodle", None), ("entity", phrase, [])],
    )
    assert _requested(original, ledger) == []


@pytest.mark.parametrize("closer", [c for c in _CLOSERS if c])
def test_harden_f1_every_other_clause_closer_still_closes_a_name(closer: str) -> None:
    # Sweep of the one closer list: only the colon is an enumeration opener.
    phrase = "Rocky Two"
    assert _veto(f"see {phrase}{closer} a boxer", phrase, "Two"), closer


@pytest.mark.parametrize("closer", [":", "\N{FULLWIDTH COLON}", "-", "\N{EM DASH}", "(", "&", "/"])
def test_harden_f1_a_colon_dash_or_opener_is_not_a_clause_closer(closer: str) -> None:
    phrase = "Rocky Two"
    assert not _veto(f"see {phrase}{closer} a boxer", phrase, "Two"), closer


def test_harden_f1_the_kinship_form_also_refuses_a_colon() -> None:
    for text, admitted in (("Vẽ ba con: mèo, chó.", False), ("Vẽ ba con, mèo.", True)):
        start = text.index("ba con")
        found = number_in_name_position(
            text, start, start + 2, entity=(start, start + 6), segment=(0, len(text))
        )
        assert found is admitted, text


# F4: one reach for every veto list.

_VETO_WORDS = (
    "frame",
    "page",
    "photo",
    "Photograph",
    "picture",
    "Take",
    "Chapter",
    "Kapitel",
    "nr",
    "khung",
    "trang",
    "tấm",
    "ảnh",
    "ví dụ",
)
_FILLERS = ("big", "red", "old", "new", "good")


@pytest.mark.parametrize("word", _VETO_WORDS)
def test_harden_f4_every_veto_list_reads_the_same_reach(word: str) -> None:
    number = "Hai" if word in {"khung", "trang", "tấm", "ảnh", "ví dụ"} else "Two"
    reach = 4
    for fillers in range(reach):  # 0..3 words between: the head ends 1..4 words before
        phrase = " ".join([word, *_FILLERS[:fillers], number])
        assert not _veto(f"see {phrase}.", phrase, number), (word, fillers)
    far = " ".join([word, *_FILLERS[:reach], number])
    assert _veto(f"see {far}.", far, number), word


def test_harden_f4_the_vietnamese_weak_nouns_of_the_review_are_vetoed() -> None:
    for phrase in (
        "khung mới đẹp Hai",
        "trang mới đẹp Hai",
        "tấm lớn đẹp Hai",
        "khung mới tinh Hai",
    ):
        assert not _veto(f"Vẽ {phrase}.", phrase, "Hai"), phrase


# Property: head concept x language x 0-2 modifiers x number x closer, with a ledger that
# mislabels the span as ENTITY, is always refused; the same shape on a name is admitted.


@st.composite
def _index_spans(draw: st.DrawFn) -> tuple[str, str, str, str, str, str]:
    language = draw(st.sampled_from(COVERED_LANGUAGES))
    concept = draw(st.sampled_from(sorted(INDEX_CONCEPTS)))
    singular, plural = parse_forms(INDEX_CONCEPTS[concept][language])
    form = draw(st.sampled_from((*singular, *plural)))
    spelling = draw(st.sampled_from(("title", "lower", "folded")))
    if spelling == "title":
        head = unicodedata.normalize("NFC", form).title()
    elif spelling == "lower":
        head = unicodedata.normalize("NFC", form)
    else:
        head = skeleton_text(form).title()
    assume(not (language == "vi" and spelling == "folded" and head.casefold() != form.casefold()))
    count = draw(st.integers(0, 2))
    before = draw(st.integers(0, count))
    modifiers = list(
        draw(st.lists(st.sampled_from(_MODIFIERS[language]), min_size=count, max_size=count))
    )
    number = draw(st.sampled_from((*_NUMBERS[language], "II")))
    closer = draw(st.sampled_from(_CLOSERS))
    phrase = " ".join([*modifiers[:before], head, *modifiers[before:], number])
    return (
        language,
        phrase,
        number,
        closer,
        head,
        " ".join([*modifiers[:before], "{}", *modifiers[before:], number]),
    )


@given(_index_spans())
def test_harden_an_index_head_span_the_ledger_calls_an_entity_is_refused_property(
    drawn: tuple[str, str, str, str, str, str],
) -> None:
    language, phrase, number, closer, _head, shape = drawn
    text = f"see {phrase}{closer}"
    event(f"language: {language}")
    assert not _veto(text, phrase, number), (language, text)
    # The control: the same shape and closer with a name for the head is admitted, so the
    # refusal above is the head's, not a side effect of the modifiers or the closer.
    name_phrase = shape.format("Rocky")
    assert _veto(f"see {name_phrase}{closer}", name_phrase, number), (language, name_phrase)
    items: list[Item] = [("event", text.rstrip(_CLOSER_CHARS), None), ("entity", phrase, [])]
    try:
        original, ledger = _prose(text, items)
    except AssertionError:
        # The planner double could not cover this closer; the veto assertion above stands.
        event("ledger not buildable")
        return
    assert _requested(original, ledger) == [], text


# F5: the residuals are bounded by the ledger, not closed by the veto. These are the forms
# still admitted when the ledger binds the span as one ENTITY and misses the COUNT or INDEX;
# ``tasks/R3_R239_HARDEN_TASK.md`` lists the same forms. Closing one changes this table.

_STILL_ADMITTED = [
    ("Vẽ ba con.", "ba con"),
    ("Vẽ ba em, mèo.", "ba em"),
    ("Draw Dogs Two.", "Dogs Two"),
    ("Draw Cats Three!", "Cats Three"),
    ("Draw Model Two.", "Model Two"),
    ("Draw Mark Two.", "Mark Two"),
    ("Draw Rank Two.", "Rank Two"),
    ("Draw Lesson Two.", "Lesson Two"),
    ("Dibuja Modelo Dos.", "Modelo Dos"),
    ("Vẽ Chuong Hai.", "Chuong Hai"),
]


@pytest.mark.parametrize(("text", "phrase"), _STILL_ADMITTED)
def test_harden_f5_the_documented_residual_forms_are_still_admitted(text: str, phrase: str) -> None:
    original, ledger = _prose(text, [("event", text.rstrip(".!"), None), ("entity", phrase, [])])
    assert _requested(original, ledger) == [phrase.casefold()], text


# Preposition stop: an image or weak noun before "of", "về", "de"... introduces a depicted
# subject; the number after it is the subject's, unless an index head or marker says so.

_PREPOSITION_LISTS = {
    "en": {"of", "about", "showing", "featuring", "with"},
    "vi": {"về", "của", "với", "cho"},
    "es": {"de", "sobre", "con"},
    "de": {"von", "über", "mit"},
    "fr": {"de", "du", "des", "sur", "avec"},
    "it": {"di", "del", "della", "su", "con"},
    "nl": {"van", "over", "met"},
    "id": {"dari", "tentang", "dengan"},
}
# Image and weak nouns of the gate's lists, by language.
_REFERENCE_NOUNS = {
    "en": ("photo", "Photograph", "page", "frame"),
    "es": ("foto", "imagen"),
    "de": ("Bild", "Abbildung"),
    "fr": ("photo", "image"),
    "it": ("foto", "immagine"),
    "nl": ("foto", "afbeelding"),
    "id": ("gambar", "foto"),
    "vi": ("ảnh", "trang", "khung"),
}


def test_the_subject_preposition_table_has_every_language_and_the_reviewed_words() -> None:
    assert set(SUBJECT_PREPOSITIONS) == set(COVERED_LANGUAGES)
    assert {language: set(words) for language, words in SUBJECT_PREPOSITIONS.items()} == (
        _PREPOSITION_LISTS
    )


@pytest.mark.parametrize("language", COVERED_LANGUAGES)
def test_a_reference_noun_before_a_subject_preposition_leaves_the_subject_number_alone(
    language: str,
) -> None:
    number = _NUMBERS[language][0]
    for noun in _REFERENCE_NOUNS[language]:
        for preposition in SUBJECT_PREPOSITIONS[language]:
            # A marked Vietnamese preposition stops only as written ("ve" may be another word).
            folded = preposition if language == "vi" else skeleton_text(preposition)
            for spelling in {preposition, folded}:
                phrase = f"Rocky {number}"
                text = f"see a {noun} {spelling} {phrase}."
                assert _veto(text, phrase, number), (language, text)
                # Without the preposition the same noun is an index position.
                bare = f"see a {noun} {phrase}."
                assert not _veto(bare, phrase, number), (language, bare)


@pytest.mark.parametrize(
    ("text", "phrase", "number", "admitted"),
    [
        ("A photo of Henry VIII.", "Henry VIII", "VIII", True),
        ("A page about Henry VIII.", "Henry VIII", "VIII", True),
        ("Ảnh của anh Hai.", "anh Hai", "Hai", True),
        ("A photo showing Henry VIII.", "Henry VIII", "VIII", True),
        ("Photo Two of Henry.", "Photo Two", "Two", False),
        ("A photo of Two.", "of Two", "Two", False),
        ("A photo of Take Two.", "Take Two", "Two", False),
        ("A photo of Chapter Two.", "Chapter Two", "Two", False),
        ("A sample of Henry VIII.", "Henry VIII", "VIII", False),
        ("Photo Number Two.", "Number Two", "Two", False),
        ("A photo Henry VIII.", "Henry VIII", "VIII", False),
        ("Một ảnh về ví dụ Hai.", "ví dụ Hai", "Hai", False),
    ],
)
def test_the_preposition_stop_admits_a_subject_and_keeps_every_index_form_refused(
    text: str, phrase: str, number: str, admitted: bool
) -> None:
    assert _veto(text, phrase, number) is admitted, text


@pytest.mark.parametrize(
    ("text", "entity", "expected"),
    [
        ("A photo of Henry VIII.", "Henry VIII", ["henry viii"]),
        ("A page about Henry VIII.", "Henry VIII", ["henry viii"]),
        ("Photo Two of Henry.", "Photo Two", []),
    ],
)
def test_a_trusted_ledger_admits_the_subject_of_a_photo_and_refuses_the_photo_index(
    text: str, entity: str, expected: list[str]
) -> None:
    original, ledger = _prose(text, [("event", text.rstrip("."), None), ("entity", entity, [])])
    assert _requested(original, ledger) == expected, text


@st.composite
def _subject_shapes(draw: st.DrawFn) -> tuple[str, str, str, str, str, int, str]:
    language = draw(st.sampled_from(COVERED_LANGUAGES))
    noun = draw(st.sampled_from(_REFERENCE_NOUNS[language]))
    preposition = draw(st.sampled_from(SUBJECT_PREPOSITIONS[language]))
    number = draw(st.sampled_from((*_NUMBERS[language], "II")))
    fillers = draw(st.integers(0, 2))
    closer = draw(st.sampled_from(_CLOSERS))
    return language, noun, preposition, number, "Rocky", fillers, closer


@given(_subject_shapes())
def test_a_reference_noun_stops_at_a_preposition_and_not_without_one_property(
    drawn: tuple[str, str, str, str, str, int, str],
) -> None:
    language, noun, preposition, number, name, fillers, closer = drawn
    modifiers = " ".join(_MODIFIERS[language][:fillers])
    middle = f"{modifiers} " if modifiers else ""
    phrase = f"{name} {number}"
    with_stop = f"see {noun} {preposition} {middle}{phrase}{closer}"
    without = f"see {noun} {middle}{phrase}{closer}"
    event(f"language: {language}")
    assert _veto(with_stop, phrase, number), with_stop
    assert not _veto(without, phrase, number), without
    # An index head inside the reach is never stopped by the preposition.
    index_phrase = f"Take {middle}{phrase}"
    assert not _veto(f"see {noun} {preposition} {index_phrase}{closer}", index_phrase, number)
