"""R-239 harden: the index-head veto vocabulary, its language parity and its reach.

Invariant: whatever the ledger says, a waived number word is never admitted in name form
when an index head (any concept of ``generation_index_heads`` in any covered language,
singular or plural, accented or folded), image noun, weak noun or index marker sits within
the one reach of ``_head_scope``, or when a colon follows it. Every test here asserts the
deterministic veto (``number_in_name_position``) on a ledger that mislabels the span as one
ENTITY with no COUNT, the failure the supplementary review reproduced.

Attempt 2 adds the collision invariant: a marked word of the prompt matches only an exact
marked table word, and no matched single-word table form (index head or subject
preposition) equals a word of ``_COLLISION_STOPLIST`` (common words and given names of the
covered languages); a form that would is flagged ``~`` in the table and matches nothing (or,
when marked, only as written).
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import assume, event, given
from hypothesis import strategies as st

from image_correction import generation_keyword_gate as gate
from image_correction.generation_index_heads import (
    HeadForm,
    all_forms,
    covered_languages,
    german_transliteration,
    index_concepts,
    parse_forms,
    subject_preposition_table,
    subject_prepositions,
)
from image_correction.generation_keyword_gate import (
    number_in_name_position,
    skeleton_text,
)
from image_correction.language_tables import active_keyword_gate_tables
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import RequirementLedger
from tests.unit.test_generation_retrieval_attacks import Item, _prose, _set

# The committed tables of ``configs/languages/keyword_gate.json`` (test-only snapshots).
COVERED_LANGUAGES = covered_languages()
INDEX_CONCEPTS = index_concepts()
SUBJECT_PREPOSITIONS = subject_preposition_table()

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
            assert all(
                form.text == form.text.strip() and form.text for form in (*singular, *plural)
            )


def test_a_table_entry_without_a_plural_or_with_a_long_form_is_rejected() -> None:
    for bad in ("size", "size |", "| sizes", "a b c | d"):
        with pytest.raises(ValueError):
            parse_forms(bad)
    assert parse_forms("bab | =") == ((HeadForm("bab"),), (HeadForm("bab"),))
    assert parse_forms("band~ | bände~") == (
        (HeadForm("band", True),),
        (HeadForm("bände", True),),
    )
    for bad in ("a b~ | c", "~ | c"):
        with pytest.raises(ValueError):
            parse_forms(bad)


def _refused_spellings(language: str, form: HeadForm) -> list[str]:
    """The spellings of ``form`` the gate must match (a ``~`` form matches fewer)."""

    written = unicodedata.normalize("NFC", form.text)
    marked = gate._marked(written.casefold())
    if form.ambiguous and not marked:
        return []  # residual R-19: matches nothing
    spellings = [written.title(), written.lower()]
    if language == "de":
        spellings.append(german_transliteration(form.text).title())
    if not form.ambiguous and not (marked and language == "vi"):
        spellings.append(skeleton_text(form.text).title())
    return spellings


def _token(word: str) -> gate._Token:
    return gate._tokens(word)[0]


@pytest.mark.parametrize("language", COVERED_LANGUAGES)
def test_every_listed_form_vetoes_its_number_as_written_and_folded(language: str) -> None:
    number = _NUMBERS[language][0]
    for form in all_forms(language):
        for spelling in _refused_spellings(language, form):
            phrase = f"{spelling} {number}"
            assert not _veto(f"see {phrase}.", phrase, number), (language, phrase)


@pytest.mark.parametrize("language", COVERED_LANGUAGES)
def test_a_flagged_form_matches_nothing_but_its_marked_spelling(language: str) -> None:
    # Residual R-19: an ambiguous unmarked form is a name; a marked one matches as written
    # (and, for German, as its transliteration) but not as its accent-stripped spelling.
    for form in all_forms(language):
        if not form.ambiguous:
            continue
        written = unicodedata.normalize("NFC", form.text)
        if not gate._marked(gate._casefold(written)):
            assert not gate._index_head(_token(written.title())), form
            continue
        stripped = skeleton_text(form.text)
        if stripped != german_transliteration(form.text):
            assert not gate._index_head(_token(stripped.title())), form
        assert gate._index_head(_token(written.title())), form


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
        ("Giày kích cỡ Tám.", "kích cỡ Tám", "Tám"),
        ("Giày cỡ Tám.", "cỡ Tám", "Tám"),
        ("Dessine le Plan Deux.", "Plan Deux", "Deux"),
        ("Dessine le Volet Deux.", "Volet Deux", "Deux"),
        ("Vẽ Cảnh quay Hai.", "Cảnh quay Hai", "Hai"),
        ("Vẽ Cú máy Hai.", "Cú máy Hai", "Hai"),
        ("Vẽ Kỳ Hai.", "Kỳ Hai", "Hai"),
        ("Vẽ Tầng Hai.", "Tầng Hai", "Hai"),
        ("Vẽ Đợt Hai.", "Đợt Hai", "Hai"),
        ("Vẽ Tùy chọn Hai.", "Tùy chọn Hai", "Hai"),
        ("Vẽ Bản in Hai.", "Bản in Hai", "Hai"),
        ("Lihat Uji coba Dua.", "Uji coba Dua", "Dua"),
        ("Lihat Ujian Dua.", "Ujian Dua", "Dua"),
        ("Zeige Indexe Zwei.", "Indexe Zwei", "Zwei"),
        ("Zeige Zahl Zwei.", "Zahl Zwei", "Zwei"),
        ("Toon Keuzen Twee.", "Keuzen Twee", "Twee"),
        ("Toon Opnamen Twee.", "Opnamen Twee", "Twee"),
        ("Toon Ronden Twee.", "Ronden Twee", "Twee"),
        ("Toon Etappen Twee.", "Etappen Twee", "Twee"),
        ("Toon Fasen Twee.", "Fasen Twee", "Twee"),
        ("Dibuja la Grabación Dos.", "Grabación Dos", "Dos"),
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
    head = draw(st.sampled_from(_refused_spellings(language, form) or ["Rocky"]))
    assume(bool(_refused_spellings(language, form)))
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
    "vi": {"về", "của", "với"},
    "es": {"sobre", "del", "de~", "con~"},
    "de": {"von", "vom", "über~", "mit"},
    "fr": {"des", "sur", "avec", "de~", "du~"},
    "it": {"del", "della", "dello", "dei", "degli", "delle", "di~", "su~", "con~"},
    "nl": {"over", "van~", "met~"},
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
    for language in COVERED_LANGUAGES:
        # Every language keeps at least one matched stop.
        assert any(not word.ambiguous for word in subject_prepositions(language)), language


@pytest.mark.parametrize("language", COVERED_LANGUAGES)
def test_a_reference_noun_before_a_subject_preposition_leaves_the_subject_number_alone(
    language: str,
) -> None:
    number = _NUMBERS[language][0]
    for noun in _REFERENCE_NOUNS[language]:
        for word in subject_prepositions(language):
            written = unicodedata.normalize("NFC", word.text)
            marked = gate._marked(written)
            # A marked preposition stops only as written ("ve" may be another word); an
            # ambiguous one ("de", "van") stops nothing: "Foto de Rocky Dos" stays refused.
            if word.ambiguous and not marked:
                spellings: set[str] = set()
            elif marked and (language == "vi" or word.ambiguous):
                spellings = {written}
                if language == "de":
                    spellings.add(german_transliteration(written))
            else:
                spellings = {written, skeleton_text(written)}
            phrase = f"Rocky {number}"
            for spelling in spellings:
                text = f"see a {noun} {spelling} {phrase}."
                assert _veto(text, phrase, number), (language, text)
            if not spellings:
                text = f"see a {noun} {written} {phrase}."
                assert not _veto(text, phrase, number), (language, text)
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
    preposition = draw(
        st.sampled_from(
            [
                unicodedata.normalize("NFC", word.text)
                for word in subject_prepositions(language)
                if not word.ambiguous
            ]
        )
    )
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


# Attempt 2, collision class: the tables are matched on every language at once, so a form
# must not equal a common word or given name of any covered language. The stoplist is built
# from the Opus and Gemini reviews plus a sweep of every table skeleton (also against the
# unaccented spellings of common Vietnamese syllables). It lists skeletons; a word that is a
# real head in its own sense ("part", "set", "case", "slot", "plan") is deliberately absent.
# A word is on the list when its non-head sense is common or it is a given name.


def _split(text: str) -> tuple[str, ...]:
    return tuple(text.split())


_COLLISION_STOPLIST: dict[str, tuple[str, ...]] = {
    "en": _split(
        "so still lot lots tour tours fall band bands rang range charge mass uber con met "
        "van de du contest protest greatest fastest hottest"
    ),
    "es": _split("toma tomas tomo muestra con de"),
    "de": _split("band bande fall falle charge rang range reiter zug grosse grossen masse zahlen"),
    "fr": _split("ensemble lot lots tour tours stade grosse masse bande con de du"),
    "it": _split("insieme voce voci campione campioni con di su"),
    "nl": _split("bedrijf bedrijven still met van"),
    "id": _split("seksi cho"),
    "vi": _split(
        "so canh muc mau pha con de di du su cho van met lan phan kieu chuong hang doan "
        "quyen bac bang dong"
    ),
}
# Given names; "tomas" is a Spanish name, "leo" and "rene" are international.
_COLLISION_NAMES = _split("tomas toma tomo henry louis edward george rocky mark guy leo rene otto")


def _stoplist() -> set[str]:
    words = {word for words in _COLLISION_STOPLIST.values() for word in words}
    return words | set(_COLLISION_NAMES)


def _form_skeletons(language: str, form: HeadForm) -> set[str]:
    return gate._form_keys(language, form)[1]


def test_no_matched_single_word_table_form_equals_a_collision_stoplist_word() -> None:
    stop = {gate._skeleton(word) for word in _stoplist()}
    # The gate's own sets, after every table was merged into them.
    assert not (gate._vocabulary().index_heads & stop), sorted(
        gate._vocabulary().index_heads & stop
    )
    assert not (gate._vocabulary().prepositions & stop), sorted(
        gate._vocabulary().prepositions & stop
    )
    assert not (gate._vocabulary().compound_tails & stop), sorted(
        gate._vocabulary().compound_tails & stop
    )
    # Table level, per language, so a failure names the entry: only a flagged form (or the
    # accent-stripped spelling of a marked flagged form) may equal a stoplist word.
    for language in COVERED_LANGUAGES:
        for form in (*all_forms(language), *subject_prepositions(language)):
            stripped = gate._skeleton(unicodedata.normalize("NFC", form.text).casefold())
            if form.ambiguous:
                assert stripped in stop, (language, form)
            elif " " not in form.text:
                assert not (_form_skeletons(language, form) & stop), (language, form)


def test_every_flagged_table_form_is_a_stoplist_word_so_no_flag_goes_stale() -> None:
    stop = {gate._skeleton(word) for word in _stoplist()}
    flagged = {
        gate._skeleton(unicodedata.normalize("NFC", form.text).casefold())
        for language in COVERED_LANGUAGES
        for form in (*all_forms(language), *subject_prepositions(language))
        if form.ambiguous
    }
    assert flagged <= stop, sorted(flagged - stop)


@pytest.mark.parametrize("word", sorted(_stoplist()))
def test_a_stoplist_word_is_neither_an_index_head_nor_a_subject_preposition(word: str) -> None:
    for spelling in (word, word.title(), word.upper()):
        token = _token(spelling)
        assert not gate._index_head(token), spelling
        assert not gate._subject_preposition(token), spelling


def _marked_variants(skeleton: str) -> set[str]:
    """Every one- or two-mark Vietnamese-style spelling of ``skeleton`` (tone, letter mark)."""

    tones = ("̀", "́", "̉", "̃", "̣")
    letter_marks = {"a": ("̆", "̂"), "e": ("̂",), "o": ("̂", "̛")}
    letter_marks["u"] = ("̛",)
    found: set[str] = set()
    for position, letter in enumerate(skeleton):
        head, tail = skeleton[: position + 1], skeleton[position + 1 :]
        if letter == "d":
            found.add(skeleton[:position] + "đ" + skeleton[position + 1 :])
        if letter not in "aeiouy":
            continue
        for tone in tones:
            found.add(head + tone + tail)
        for mark in letter_marks.get(letter, ()):
            found.add(head + mark + tail)
            for tone in tones:
                found.add(head + mark + tone + tail)
    return {
        unicodedata.normalize("NFC", item)
        for item in found
        if gate._marked(unicodedata.normalize("NFC", item))
    }


def test_a_marked_word_never_matches_an_unmarked_table_form_of_another_language() -> None:
    # Opus F1 class: "dễ/để/đề" are not "de", "văn" is not "van", "chó" is not "cho", "dì" is
    # not "di". Every marked spelling of every table skeleton is a head or preposition only
    # when it is an exact marked table word (or a compound that ends with one).
    checked = 0
    for skeleton in sorted(gate._vocabulary().index_heads | gate._vocabulary().prepositions):
        for variant in _marked_variants(skeleton):
            token = _token(variant)
            if token.folded != variant.casefold():
                continue
            checked += 1
            if token.folded not in gate._vocabulary().exact_index_heads and not gate._compound_head(
                token.folded,
                gate._vocabulary().exact_compound_tails | gate._vocabulary().compound_tails,
            ):
                assert not gate._index_head(token), variant
            if token.folded not in gate._vocabulary().exact_prepositions:
                assert not gate._subject_preposition(token), variant
    assert checked > 5000


@pytest.mark.parametrize(
    ("text", "phrase", "number", "admitted"),
    [
        # Opus F1: marked Vietnamese words that read as foreign prepositions stopped the reach
        # of a weak noun (wrong admission) and were never a name head (over-block).
        ("Vẽ khung dễ thương Hai.", "khung dễ thương Hai", "Hai", False),
        ("Vẽ trang dễ thương Hai.", "trang dễ thương Hai", "Hai", False),
        ("Vẽ tấm dễ thương Hai.", "tấm dễ thương Hai", "Hai", False),
        ("Vẽ khung để đẹp Hai.", "khung để đẹp Hai", "Hai", False),
        ("Vẽ khung chó đẹp Hai.", "khung chó đẹp Hai", "Hai", False),
        ("Vẽ trang dì mới Hai.", "trang dì mới Hai", "Hai", False),
        ("Vẽ khung đi đẹp Hai.", "khung đi đẹp Hai", "Hai", False),
        ("Vẽ tấm dữ dội Hai.", "tấm dữ dội Hai", "Hai", False),
        ("Vẽ khung cơn mưa Hai.", "khung cơn mưa Hai", "Hai", False),
        ("Vẽ trang sử mới Hai.", "trang sử mới Hai", "Hai", False),
        ("Vẽ khung xinh đẹp Hai.", "khung xinh đẹp Hai", "Hai", False),
        ("Vẽ Lê Văn Tám.", "Văn Tám", "Tám", True),
        ("Vẽ ông Nguyễn Văn Hai.", "Nguyễn Văn Hai", "Hai", True),
        ("Vẽ chú Văn Ba.", "Văn Ba", "Ba", True),
        ("Vẽ dì Hai.", "dì Hai", "Hai", True),
        ("Vẽ dì Ba.", "dì Ba", "Ba", True),
        ("Vẽ sư Ba.", "sư Ba", "Ba", True),
        ("Vẽ anh Ba.", "anh Ba", "Ba", True),
        # The named forms of the task.
        ("Henry VIII.", "Henry VIII", "VIII", True),
        ("A photo of Henry VIII.", "Henry VIII", "VIII", True),
        ("Draw Toy Story Two.", "Toy Story Two", "Two", True),
        # Decision (attempt 2): "Rock Band Two" is a game and a band name, so "band" is no
        # head; the German "Band Zwei" (volume) is residual R-19.
        ("Draw Rock Band Two.", "Rock Band Two", "Two", True),
        ("Draw Jazz Band Three.", "Jazz Band Three", "Three", True),
        # Opus F3 / Gemini: English and name homographs of foreign table forms.
        ("Draw the fall of Louis XVI.", "Louis XVI", "XVI", True),
        ("A lot of Henry VIII.", "Henry VIII", "VIII", True),
        ("A tour of Henry VIII.", "Henry VIII", "VIII", True),
        ("Draw my band Henry VIII.", "Henry VIII", "VIII", True),
        ("Draw King Tomas Two.", "Tomas Two", "Two", True),
        ("Draw King Tomás VIII.", "Tomás VIII", "VIII", True),
        ("Draw Saint Thomas Two.", "Thomas Two", "Two", True),
        ("Draw Champion Leo Two.", "Leo Two", "Two", True),
        ("Draw Margaret Cho Two.", "Cho Two", "Two", True),
        # Still refused: a real head or image noun in reach.
        ("A photo Henry VIII.", "Henry VIII", "VIII", False),
        ("Draw Take Two.", "Take Two", "Two", False),
        ("Draw Chapter Two.", "Chapter Two", "Two", False),
    ],
)
def test_harden_a2_the_reviewed_names_and_collision_rows(
    text: str, phrase: str, number: str, admitted: bool
) -> None:
    assert _veto(text, phrase, number) is admitted, text


@pytest.mark.parametrize(
    ("text", "entity", "expected"),
    [
        ("Henry VIII.", "Henry VIII", ["henry viii"]),
        ("A photo of Henry VIII.", "Henry VIII", ["henry viii"]),
        ("Vẽ Lê Văn Tám.", "Lê Văn Tám", ["lê văn tám"]),
        ("Vẽ Nguyễn Văn Hai.", "Nguyễn Văn Hai", ["nguyễn văn hai"]),
        ("Vẽ dì Hai.", "dì Hai", ["dì hai"]),
        ("Draw Toy Story Two.", "Toy Story Two", ["toy story two"]),
        ("Draw Rock Band Two.", "Rock Band Two", ["rock band two"]),
        ("Vẽ anh Ba.", "anh Ba", ["anh ba"]),
        ("Vẽ khung dễ thương Hai.", "khung dễ thương Hai", []),
    ],
)
def test_harden_a2_a_trusted_ledger_row_of_the_reviewed_names(
    text: str, entity: str, expected: list[str]
) -> None:
    original, ledger = _prose(text, [("event", text.rstrip("."), None), ("entity", entity, [])])
    assert _requested(original, ledger) == expected, text


# F-01: a name closed by a CJK or fullwidth bracket ("「Landmark 81」") closes its clause like
# ")" does. The class is Unicode "Pe" (close punctuation) beside the ASCII set; "Pf" stays out
# because U+2019 is an apostrophe ("Landmark 81's"). CJK sentence punctuation is not a bracket
# and stays a counting position (open item).
_PE_CHARACTERS = tuple(
    chr(code) for code in range(0x110000) if unicodedata.category(chr(code)) == "Pe"
)


@pytest.mark.parametrize(
    ("text", "phrase", "number", "admitted"),
    [
        ("Draw 「Henry VIII」.", "Henry VIII", "VIII", True),
        ("「Henry VIII」", "Henry VIII", "VIII", True),
        ("Draw 『Toy Story Two』.", "Toy Story Two", "Two", True),
        ("Draw 【Henry VIII】", "Henry VIII", "VIII", True),
        (
            "Draw \N{FULLWIDTH LEFT PARENTHESIS}Henry VIII\N{FULLWIDTH RIGHT PARENTHESIS}",
            "Henry VIII",
            "VIII",
            True,
        ),
        ("Draw 〈Henry VIII〉 now", "Henry VIII", "VIII", True),
        # A word, a possessive or CJK sentence punctuation after the name still counts.
        ("Draw 「Henry VIII dogs」", "Henry VIII", "VIII", False),
        ("Draw 「Henry VIII and cats」", "Henry VIII", "VIII", False),
        ("Draw Henry VIII\N{RIGHT SINGLE QUOTATION MARK}s portrait", "Henry VIII", "VIII", False),
        ("Draw Henry VIII。", "Henry VIII", "VIII", False),
        ("Draw Henry VIII、", "Henry VIII", "VIII", False),
        # An opening bracket before a head the veto refuses keeps the refusal.
        ("Draw 「Take Two」", "Take Two", "Two", False),
        ("Draw 「A photo Henry VIII」", "Henry VIII", "VIII", False),
    ],
)
def test_f01_a_cjk_or_fullwidth_closing_bracket_closes_the_name_clause(
    text: str, phrase: str, number: str, admitted: bool
) -> None:
    assert _veto(text, phrase, number) is admitted, text


def test_f01_the_whole_bracketed_text_may_be_the_entity() -> None:
    # The ENTITY span may include both brackets; the opening one is no counting position.
    text = "Draw 「Henry VIII」"
    start = text.index("「")
    number = text.index("VIII")
    assert number_in_name_position(
        text, number, number + 4, entity=(start, len(text)), segment=(0, len(text))
    )


def test_f01_every_unicode_close_punctuation_character_closes_the_clause() -> None:
    assert len(_PE_CHARACTERS) > 50  # the class is read from unicodedata, not assumed
    refused = [
        character
        for character in _PE_CHARACTERS
        if not _veto(f"Draw Henry VIII{character}", "Henry VIII", "VIII")
    ]
    assert refused == []


@given(
    character=st.characters(
        whitelist_categories=("Pe", "Pf", "Pi", "Ps", "Po", "Pd", "Pc"),
    )
)
def test_f01_property_only_the_ascii_closers_and_close_punctuation_close_a_name(
    character: str,
) -> None:
    """Invariant: a punctuation mark closes the name clause iff it is a listed ASCII or
    quotation closer or Unicode Pe; an apostrophe, a dash, an opener or a sentence mark does not."""

    listed = character in _CLOSER_CHARS or character == "»"
    expected = listed or unicodedata.category(character) == "Pe"
    assert _veto(f"Draw Henry VIII{character}", "Henry VIII", "VIII") is expected, repr(character)


# F2: German and Dutch write index and measure heads as closed compounds.


@pytest.mark.parametrize(
    ("text", "phrase", "number"),
    [
        ("Bildnummer Zwei.", "Bildnummer Zwei", "Zwei"),
        ("Zeige Hausnummer Zwei.", "Hausnummer Zwei", "Zwei"),
        ("Seitenzahl Zwei.", "Seitenzahl Zwei", "Zwei"),
        ("Schuhgröße Acht.", "Schuhgröße Acht", "Acht"),
        ("Kleidergröße Acht.", "Kleidergröße Acht", "Acht"),
        ("Schuhgroesse Acht.", "Schuhgroesse Acht", "Acht"),
        ("Schuhgrösse Acht.", "Schuhgrösse Acht", "Acht"),
        ("Buchkapitel Zwei.", "Buchkapitel Zwei", "Zwei"),
        ("Schoenmaat Acht.", "Schoenmaat Acht", "Acht"),
        ("Kledingmaat Acht.", "Kledingmaat Acht", "Acht"),
        ("Hoofdstukken Twee.", "Hoofdstukken Twee", "Twee"),
        ("Bildnummern Zwei.", "Bildnummern Zwei", "Zwei"),
    ],
)
def test_harden_a2_f2_a_german_or_dutch_compound_ending_in_a_head_is_vetoed(
    text: str, phrase: str, number: str
) -> None:
    assert not _veto(text, phrase, number)
    original, ledger = _prose(text, [("event", text.rstrip("."), None), ("entity", phrase, [])])
    assert _requested(original, ledger) == []


@pytest.mark.parametrize(
    "word",
    [
        "Greatest",  # English "-test": the table word "test" is English, never a tail
        "Contest",
        "Mustermann",
        "Urteil",  # stem shorter than the minimum
        "Abteil",
        "Rembrandt",
        "Nguyen",
    ],
)
def test_harden_a2_f2_the_compound_rule_keeps_its_stem_and_language_bounds(word: str) -> None:
    token = _token(word)
    assert not gate._compound_head(token.skeleton, gate._vocabulary().compound_tails)
    assert not gate._index_head(token)


def test_harden_a2_f2_the_compound_tails_are_german_and_dutch_forms_only() -> None:
    assert {"nummer", "zahl", "maat", "groesse", "kapitel"} <= gate._vocabulary().compound_tails
    assert "grösse" in gate._vocabulary().exact_compound_tails
    assert not ({"test", "design", "index", "phase", "pose"} & gate._vocabulary().compound_tails)
    # Other languages are matched as whole words only ("Capítulo" is a head, "Minicapitulo" not).
    assert not (
        {"chapitre", "capitulo", "ejemplo", "esempio", "bagian", "contoh"}
        & gate._vocabulary().compound_tails
    )
    assert all(
        len(tail) >= active_keyword_gate_tables().min_compound_tail
        for tail in gate._vocabulary().compound_tails
    )


# F3, truthful residuals (observed behaviour, pinned): what is admitted when the ledger errs.

_RESIDUAL_R19 = [
    ("Draw Band Zwei.", "Band Zwei"),
    ("Draw Fall Zwei.", "Fall Zwei"),
    ("Draw Charge Zwei.", "Charge Zwei"),
    ("Draw Rang Zwei.", "Rang Zwei"),
    ("Draw Reiter Zwei.", "Reiter Zwei"),
    ("Draw Zug Zwei.", "Zug Zwei"),
    ("Draw Zahlen Zwei.", "Zahlen Zwei"),
    ("Draw Grosse Acht.", "Grosse Acht"),
    ("Draw Mass Acht.", "Mass Acht"),
    ("Draw Lot Deux.", "Lot Deux"),
    ("Draw Tour Deux.", "Tour Deux"),
    ("Draw Ensemble Deux.", "Ensemble Deux"),
    ("Draw Stade Deux.", "Stade Deux"),
    ("Draw Insieme Due.", "Insieme Due"),
    ("Draw Voce Due.", "Voce Due"),
    ("Draw Campione Due.", "Campione Due"),
    ("Draw Bedrijf Twee.", "Bedrijf Twee"),
    ("Draw Toma Dos.", "Toma Dos"),
    ("Draw Tomo Dos.", "Tomo Dos"),
    ("Draw Muestra Dos.", "Muestra Dos"),
    ("Draw Seksi Dua.", "Seksi Dua"),
    ("Draw Still Two.", "Still Two"),
    ("Vẽ Pha Hai.", "Pha Hai"),
    ("Vẽ So Hai.", "So Hai"),
    ("Vẽ Canh Hai.", "Canh Hai"),
    ("Vẽ Muc Hai.", "Muc Hai"),
    ("Vẽ Mau Hai.", "Mau Hai"),
    # F3: R-16 is admitted, not refused ("the" is no stop); R-10 lost "Série Deux"/"Seri Dua".
    ("Draw the Two.", "the Two"),
    ("Draw a frame of nice Two.", "nice Two"),
    ("Draw a page of nice Two.", "nice Two"),
]


@pytest.mark.parametrize(("text", "phrase"), _RESIDUAL_R19)
def test_harden_a2_f3_the_documented_collision_residuals_are_admitted(
    text: str, phrase: str
) -> None:
    number = phrase.split()[-1]
    assert _veto(text, phrase, number), text


@pytest.mark.parametrize(
    ("text", "phrase", "number"),
    [
        ("Draw Série Deux.", "Série Deux", "Deux"),
        ("Draw Seri Dua.", "Seri Dua", "Dua"),
        ("Draw Bände Zwei.", "Bände Zwei", "Zwei"),
        ("Draw Baende Zwei.", "Baende Zwei", "Zwei"),
        ("Draw Größe Acht.", "Größe Acht", "Acht"),
        ("Draw Groesse Acht.", "Groesse Acht", "Acht"),
        ("Draw Fälle Zwei.", "Fälle Zwei", "Zwei"),
        ("Draw Ränge Zwei.", "Ränge Zwei", "Zwei"),
        ("Draw Stills Two.", "Stills Two", "Two"),
        ("Draw Tomos Dos.", "Tomos Dos", "Dos"),
        ("Draw Muestras Dos.", "Muestras Dos", "Dos"),
        ("Draw Zahl Zwei.", "Zahl Zwei", "Zwei"),
    ],
)
def test_harden_a2_f3_the_closed_forms_of_the_flagged_words_stay_refused(
    text: str, phrase: str, number: str
) -> None:
    assert not _veto(text, phrase, number), text


def test_harden_a2_the_flagged_prepositions_stop_nothing() -> None:
    for text in (
        "A photo de Henry VIII.",
        "A photo van Henry VIII.",
        "A photo met Henry VIII.",
        "A photo con Henry VIII.",
        "A photo di Henry VIII.",
        "A photo uber Henry VIII.",
    ):
        assert not _veto(text, "Henry VIII", "VIII"), text
    for text in (
        "Ein Bild über Henry VIII.",
        "Ein Bild ueber Henry VIII.",
        "Ein Bild von Henry VIII.",
        "Ein Bild vom Henry VIII.",
        "Una foto del Henry VIII.",
        "Una foto dello Henry VIII.",
        "Foto's over Henry VIII.",
    ):
        assert _veto(text, "Henry VIII", "VIII"), text


# F4: a preposition is never a name head, and the reach after the number is enforced.


@pytest.mark.parametrize(
    "preposition", ["of", "about", "with", "showing", "von", "mit", "sur", "avec", "dari", "của"]
)
def test_harden_a2_f4_a_preposition_is_never_a_name_head(preposition: str) -> None:
    text = f"Draw the best {preposition} Two."
    assert not _veto(text, f"{preposition} Two", "Two"), text
    assert _veto("Draw the best Rocky Two.", "Rocky Two", "Two")


@pytest.mark.parametrize("word", ["photo", "frame", "Take", "Chapter", "nr", "ảnh", "ví dụ"])
def test_harden_a2_f4_the_reach_after_the_number_is_enforced(word: str) -> None:
    number = "Hai" if word in {"ảnh", "ví dụ"} else "Two"
    name = f"Rocky {number}"
    # The veto word is the first or the second word after the number: refused.
    for text in (f"Draw {name}, {word}.", f"Draw {name}, the {word}."):
        assert not _veto(text, name, number), text
    far = f"Draw {name}, the big red {word}."  # four words after: outside the reach
    assert _veto(far, name, number), far


# Attempt 3: marked stems, eszett, Vietnamese tone placement, pinned boundaries.


@pytest.mark.parametrize(
    ("text", "phrase", "number"),
    [
        ("Zeige Rückennummer Acht.", "Rückennummer Acht", "Acht"),
        ("Rückennummer Zwei.", "Rückennummer Zwei", "Zwei"),
        ("Übungsnummer Zwei.", "Übungsnummer Zwei", "Zwei"),
        ("Schülernummer Zwei.", "Schülernummer Zwei", "Zwei"),
        ("Gerätenummer Zwei.", "Gerätenummer Zwei", "Zwei"),
        ("Größennummer Zwei.", "Größennummer Zwei", "Zwei"),
        ("Hörbuchkapitel Zwei.", "Hörbuchkapitel Zwei", "Zwei"),
        ("Prüfungsteil Zwei.", "Prüfungsteil Zwei", "Zwei"),
        ("Lösungsvariante Zwei.", "Lösungsvariante Zwei", "Zwei"),
        ("Übungsbeispiel Zwei.", "Übungsbeispiel Zwei", "Zwei"),
        ("Bühnenbildentwurf Zwei.", "Bühnenbildentwurf Zwei", "Zwei"),
        ("Ideeënnummer Twee.", "Ideeënnummer Twee", "Twee"),
        ("Rueckennummer Zwei.", "Rueckennummer Zwei", "Zwei"),
        ("Ruckennummer Zwei.", "Ruckennummer Zwei", "Zwei"),
        ("Schuhgrösse Acht.", "Schuhgrösse Acht", "Acht"),
        ("Bildbände Zwei.", "Bildbände Zwei", "Zwei"),
        # Eszett is a mark: the flagged "Maß" matches as written, in a compound too.
        ("Draw Maß Acht.", "Maß Acht", "Acht"),
        ("Draw Maße Acht.", "Maße Acht", "Acht"),
        ("Draw Schuhmaß Acht.", "Schuhmaß Acht", "Acht"),
        # The compound stem boundary is three letters.
        ("Hutnummer Zwei.", "Hutnummer Zwei", "Zwei"),
        # Vietnamese heads in both tone styles and unaccented pair spellings.
        ("Vẽ tùy chọn Hai.", "tùy chọn Hai", "Hai"),
        ("Vẽ tuỳ chọn Hai.", "tuỳ chọn Hai", "Hai"),
        ("Vẽ Tuỳ Chọn Hai.", "Tuỳ Chọn Hai", "Hai"),
        ("Vẽ vi du Hai.", "vi du Hai", "Hai"),
        ("Vẽ ban in Hai.", "ban in Hai", "Hai"),
    ],
)
def test_harden_a3_compound_eszett_tone_and_pair_rows_are_refused(
    text: str, phrase: str, number: str
) -> None:
    assert not _veto(text, phrase, number), text


@pytest.mark.parametrize(
    ("text", "phrase", "number"),
    [
        ("Vẽ vì đủ Hai.", "vì đủ Hai", "Hai"),  # marked words are not the unaccented pair
        ("Draw Mass Acht.", "Mass Acht", "Acht"),  # R-19: the eszett is not "ss"
        ("Draw Hut Zwei.", "Hut Zwei", "Zwei"),
    ],
)
def test_harden_a3_the_declared_admissions_stay(text: str, phrase: str, number: str) -> None:
    assert _veto(text, phrase, number), text


@pytest.mark.parametrize(
    ("old", "new"),
    [("tuỳ", "tùy"), ("hoà", "hòa"), ("khoẻ", "khỏe"), ("thuý", "thúy")],
)
def test_harden_a3_vietnamese_tone_placement_is_one_table_spelling(old: str, new: str) -> None:
    assert {old, new} <= gate._tone_spellings(old)
    assert {old, new} <= gate._tone_spellings(new)


@pytest.mark.parametrize("word", ["quý", "quà", "quả", "múa", "mùa"])
def test_harden_a3_the_tone_spellings_keep_other_words(word: str) -> None:
    assert gate._tone_spellings(word) == {word}


@pytest.mark.parametrize("word", ["poésie", "Zoé", "huésped", "Tuỳ", "Hoà"])
def test_harden_a3_prompt_text_is_never_tone_rewritten(word: str) -> None:
    assert gate._fold(word) == unicodedata.normalize("NFC", word).casefold()


def test_harden_a3_a_vietnamese_table_word_registers_both_tone_styles() -> None:
    exact, _ = gate._form_keys("vi", HeadForm("hòa"))
    assert exact == {"hòa", "hoà"}
    exact, _ = gate._form_keys("fr", HeadForm("poésie"))
    assert exact == {"poésie"}
