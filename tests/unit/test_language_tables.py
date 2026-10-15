"""R-255: the language data files are validated, refused when wrong, bound into evidence and used.

Disabling a language only makes a check stricter (decision 314): the gate has no language
switch and a disabled numeral reader leaves the reading incomplete.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
import shutil
import unicodedata
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import (
    cli,
    config,
    flux2_private_http,
    gemini_reference_smoke,
    image_generation,
    images_edit_served_evidence,
    qwen21_qualification,
    reviewed_placement,
    wp8_evaluation,
)
from image_correction import generation_keyword_gate as gate
from image_correction import language_tables as tables_module
from image_correction.auto_reference_safety import _raw_refuses
from image_correction.count_numerals import WORD_READERS, read_word_numerals
from image_correction.generation_retrieval import _words
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError
from image_correction.language_tables import (
    KEYWORD_GATE_RELATIVE_PATH,
    NUMERALS_RELATIVE_PATH,
    KeywordGateTables,
    LanguageTablesError,
    NumeralLanguages,
    activate_keyword_gate_tables,
    activate_numeral_languages,
    active_keyword_gate_tables,
    active_numeral_languages,
    configure_language_data_root,
    configure_language_data_root_if_present,
    content_digest,
    language_data_binding_bytes,
    language_data_root,
    load_keyword_gate_tables,
    load_numeral_languages,
    parse_word,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
KNOWN_READERS = frozenset(WORD_READERS)


def _gate_data() -> dict[str, Any]:
    text = (REPO_ROOT / KEYWORD_GATE_RELATIVE_PATH).read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def _numeral_data() -> dict[str, Any]:
    text = (REPO_ROOT / NUMERALS_RELATIVE_PATH).read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def _sealed(data: dict[str, Any]) -> dict[str, Any]:
    return {**data, "digest": content_digest(data)}


def _project(
    tmp_path: Path,
    gate_data: dict[str, Any] | None = None,
    numeral_data: dict[str, Any] | None = None,
    *,
    seal: bool = True,
) -> Path:
    """A project root whose language files hold the given (sealed) data."""

    root = tmp_path / "project"
    (root / "configs" / "languages").mkdir(parents=True)
    for relative, data in (
        (KEYWORD_GATE_RELATIVE_PATH, _gate_data() if gate_data is None else gate_data),
        (NUMERALS_RELATIVE_PATH, _numeral_data() if numeral_data is None else numeral_data),
    ):
        (root / relative).write_text(
            json.dumps(_sealed(data) if seal else data, ensure_ascii=False), encoding="utf-8"
        )
    return root


@pytest.fixture
def restore_tables() -> Iterator[None]:
    gate_tables = active_keyword_gate_tables()
    numerals = active_numeral_languages(KNOWN_READERS)
    yield
    activate_keyword_gate_tables(gate_tables)
    activate_numeral_languages(numerals)


def test_committed_files_carry_the_values_that_were_built_into_the_source() -> None:
    tables = load_keyword_gate_tables(REPO_ROOT)
    assert tables.languages == ("en", "es", "de", "fr", "it", "nl", "id", "vi")
    assert (tables.window, tables.head_reach, tables.head_after) == (2, 4, 2)
    assert (tables.min_compound_tail, tables.min_compound_stem) == (4, 3)
    assert tables.compound_languages == ("de", "nl")
    assert tables.reference_window == 2
    assert (tables.min_plural_word, tables.min_affix_word) == (3, 3)
    numerals = load_numeral_languages(KNOWN_READERS, REPO_ROOT)
    assert set(numerals.enabled_languages) == KNOWN_READERS


_MUTATIONS: list[Callable[[dict[str, Any]], object]] = [
    lambda d: d.pop("gate"),
    lambda d: d.update(extra=1),
    lambda d: d["gate"].pop("head_reach"),
    lambda d: d["gate"].update(unknown=1),
    lambda d: d["gate"].update(window=0),
    lambda d: d["gate"].update(window=17),
    lambda d: d["gate"].update(window=True),
    lambda d: d["gate"].update(window=2.0),
    lambda d: d["gate"].update(head_after=-1),
    lambda d: d["gate"].update(min_compound_tail=1),
    lambda d: d["gate"].update(min_compound_stem=0),
    lambda d: d["gate"].update(compound_languages=["fr", "zz"]),
    lambda d: d["gate"].update(compound_languages=[]),
    lambda d: d["reference_safety"].update(window=0),
    lambda d: d["retrieval"].update(min_plural_word=1),
    lambda d: d["retrieval"].pop("min_affix_word"),
    lambda d: d.update(schema="another-schema"),
    lambda d: d.update(schema="keyword-gate-language-tables-v1"),
    # The gate has no language switch (a switch would not be monotone): the key is unknown.
    lambda d: d.update(enabled_languages=["en"]),
    lambda d: d["index_concepts"]["index"].pop("vi"),
    lambda d: d["index_concepts"]["index"].update(en="index"),
    lambda d: d["index_concepts"]["index"].update(en="a b c | d"),
    lambda d: d["index_concepts"]["index"].update(en=7),
    lambda d: d.update(index_concepts={}),
    lambda d: d["subject_prepositions"].pop("vi"),
    lambda d: d["subject_prepositions"].update(en=[]),
    lambda d: d["subject_prepositions"].update(en=["of~"]),
]


@pytest.mark.parametrize("mutate", _MUTATIONS)
def test_keyword_gate_tables_refuse_a_missing_unknown_or_out_of_range_field(
    tmp_path: Path, mutate: Callable[[dict[str, Any]], object]
) -> None:
    data = copy.deepcopy(_gate_data())
    mutate(data)
    with pytest.raises(LanguageTablesError):
        load_keyword_gate_tables(_project(tmp_path, gate_data=data))


def test_keyword_gate_tables_without_english_rows_are_refused_not_a_key_error(
    tmp_path: Path,
) -> None:
    data = copy.deepcopy(_gate_data())
    for row in data["index_concepts"].values():
        row.pop("en")
    data["subject_prepositions"].pop("en")
    with pytest.raises(LanguageTablesError, match="'en'"):
        load_keyword_gate_tables(_project(tmp_path, gate_data=data))


def test_an_installed_table_without_english_still_builds_a_vocabulary(
    restore_tables: None,
) -> None:
    full = active_keyword_gate_tables()
    rows = {
        name: {language: entry for language, entry in row.items() if language != "en"}
        for name, row in full.index_concepts.items()
    }
    prepositions = {k: v for k, v in full.subject_prepositions.items() if k != "en"}
    activate_keyword_gate_tables(
        dataclasses.replace(
            full,
            languages=tuple(language for language in full.languages if language != "en"),
            index_concepts=rows,
            subject_prepositions=prepositions,
        )
    )
    assert "kapitel" in gate._vocabulary().index_heads


def test_keyword_gate_tables_refuse_a_missing_duplicate_or_foreign_file(tmp_path: Path) -> None:
    with pytest.raises(LanguageTablesError, match="missing or outside"):
        load_keyword_gate_tables(tmp_path)
    root = _project(tmp_path)
    duplicated = root / "configs" / "languages" / "keyword_gate.json"
    duplicated.write_text('{"schema": "a", "schema": "b"}', encoding="utf-8")
    with pytest.raises(LanguageTablesError, match="repeats a key"):
        load_keyword_gate_tables(root)
    duplicated.write_text("[1, 2", encoding="utf-8")
    with pytest.raises(LanguageTablesError, match="not valid JSON"):
        load_keyword_gate_tables(root)
    duplicated.write_text("[1]", encoding="utf-8")
    with pytest.raises(LanguageTablesError, match="JSON object"):
        load_keyword_gate_tables(root)


def test_a_table_nested_past_the_stored_bound_is_refused_before_parsing(tmp_path: Path) -> None:
    root = _project(tmp_path)
    path = root / KEYWORD_GATE_RELATIVE_PATH
    deep = '{"gate": ' + "[" * MAX_STORED_JSON_DEPTH + "]" * MAX_STORED_JSON_DEPTH + "}"
    path.write_text(deep, encoding="utf-8")
    with pytest.raises(LanguageTablesError, match="not valid JSON") as refused:
        load_keyword_gate_tables(root)
    assert isinstance(refused.value.__cause__, JsonDepthError)
    with pytest.raises(JsonDepthError):
        tables_module.seal_file(path)
    assert path.read_text(encoding="utf-8") == deep


@pytest.mark.parametrize(
    "data",
    [
        {"schema": "numeral-languages-v1"},
        {"schema": "numeral-languages-v1", "enabled_languages": []},
        {"schema": "numeral-languages-v1", "enabled_languages": ["de", "xx"]},
        {"schema": "numeral-languages-v1", "enabled_languages": ["en"]},
        {"schema": "other", "enabled_languages": ["de"]},
        {"schema": "numeral-languages-v1", "enabled_languages": ["de"], "extra": 1},
        {"schema": "numeral-languages-v1", "enabled_languages": ["de", "de"]},
        {"schema": "numeral-languages-v1", "enabled_languages": ["DE"]},
    ],
)
def test_numeral_languages_refuse_a_missing_unknown_or_unreadable_language(
    tmp_path: Path, data: dict[str, Any]
) -> None:
    with pytest.raises(LanguageTablesError):
        load_numeral_languages(KNOWN_READERS, _project(tmp_path, numeral_data=data))


# F2: the files carry their own digest, which is verified at load ---------------------------


def test_a_table_edited_without_resealing_is_refused(tmp_path: Path) -> None:
    root = _project(tmp_path)
    path = root / KEYWORD_GATE_RELATIVE_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    data["gate"]["window"] = 3
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(LanguageTablesError, match="declared digest"):
        load_keyword_gate_tables(root)
    numerals = root / NUMERALS_RELATIVE_PATH
    data = json.loads(numerals.read_text(encoding="utf-8"))
    data["enabled_languages"] = ["de"]
    numerals.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(LanguageTablesError, match="declared digest"):
        load_numeral_languages(KNOWN_READERS, root)


@pytest.mark.parametrize("digest", [None, "", "abc", "G" * 64, "0" * 63, 7])
def test_a_missing_or_malformed_digest_is_refused(tmp_path: Path, digest: object) -> None:
    data = _gate_data()
    if digest is None:
        data.pop("digest")
    else:
        data["digest"] = digest
    root = _project(tmp_path, gate_data=data, seal=False)
    with pytest.raises(LanguageTablesError, match="content digest"):
        load_keyword_gate_tables(root)


def test_the_digest_ignores_line_endings_and_key_order(tmp_path: Path) -> None:
    root = _project(tmp_path)
    path = root / KEYWORD_GATE_RELATIVE_PATH
    reordered = json.loads(path.read_text(encoding="utf-8"))
    pretty = json.dumps(dict(reversed(list(reordered.items()))), indent=2, ensure_ascii=False)
    path.write_bytes(pretty.replace("\n", "\r\n").encode("utf-8"))
    assert load_keyword_gate_tables(root).digest == active_keyword_gate_tables().digest


def test_the_committed_files_are_sealed() -> None:
    for relative in (KEYWORD_GATE_RELATIVE_PATH, NUMERALS_RELATIVE_PATH):
        data = json.loads((REPO_ROOT / relative).read_text(encoding="utf-8"))
        assert data["digest"] == content_digest(data), relative


# F3: the files resolve against the project root and stay inside it -------------------------


def test_the_files_resolve_against_the_configured_root_not_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    decoy = _project(tmp_path / "decoy", gate_data={**_gate_data(), "retrieval": {}})
    monkeypatch.chdir(decoy)
    assert load_keyword_gate_tables(REPO_ROOT).min_plural_word == 3
    configure_language_data_root(REPO_ROOT)
    assert language_data_root() == REPO_ROOT.resolve()


def test_a_data_path_outside_the_root_or_through_traversal_is_refused(tmp_path: Path) -> None:
    root = _project(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_bytes((root / KEYWORD_GATE_RELATIVE_PATH).read_bytes())
    for candidate in (Path("..") / "outside.json", outside):
        with pytest.raises(LanguageTablesError, match="outside the project root"):
            load_keyword_gate_tables(root, candidate)


def test_a_link_that_leaves_the_root_is_refused(tmp_path: Path) -> None:
    root = _project(tmp_path)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keyword_gate.json").write_bytes((root / KEYWORD_GATE_RELATIVE_PATH).read_bytes())
    link = root / "configs" / "linked"
    try:
        os.symlink(foreign, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    with pytest.raises(LanguageTablesError, match="outside the project root"):
        load_keyword_gate_tables(root, Path("configs") / "linked" / "keyword_gate.json")


def test_an_unconfigured_root_fails_clearly_and_a_root_without_files_drops_the_old_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert language_data_root() == REPO_ROOT.resolve()
    assert not configure_language_data_root_if_present(tmp_path)
    assert not tables_module.language_data_root_configured()
    root = _project(
        tmp_path / "other", numeral_data={**_numeral_data(), "enabled_languages": ["de"]}
    )
    assert configure_language_data_root_if_present(root)
    assert active_numeral_languages(KNOWN_READERS).enabled_languages == ("de",)
    monkeypatch.setattr(tables_module, "_ROOT", None)
    monkeypatch.setattr(tables_module, "_KEYWORD_GATE", None)
    with pytest.raises(LanguageTablesError, match="not configured"):
        active_keyword_gate_tables()
    with pytest.raises(LanguageTablesError, match="not a project directory"):
        configure_language_data_root(tmp_path / "absent")


# F3 (P3): table words are NFC ---------------------------------------------------------------


def test_a_decomposed_table_word_equals_its_composed_spelling() -> None:
    decomposed = unicodedata.normalize("NFD", "poésie")
    assert decomposed != "poésie"
    assert parse_word(decomposed).text == "poésie"
    assert parse_word(decomposed + "~").ambiguous


# The configured values reach the consumers --------------------------------------------------


def test_a_configured_head_reach_decides_how_far_the_veto_looks(
    tmp_path: Path, restore_tables: None
) -> None:
    text = "a b c d e f g h i"
    words = gate._tokens(text)
    assert gate._head_scope(words, 6)[:2] == (2, 9)
    data = _gate_data()
    data["gate"].update(head_reach=1, head_after=0)
    activate_keyword_gate_tables(load_keyword_gate_tables(_project(tmp_path, gate_data=data)))
    assert gate._head_scope(words, 6)[:2] == (5, 7)


def test_configured_compound_minima_and_languages_reach_the_head_vocabulary(
    tmp_path: Path, restore_tables: None
) -> None:
    assert "nummer" in gate._vocabulary().compound_tails
    data = _gate_data()
    data["gate"].update(compound_languages=["nl"], min_compound_tail=6, min_compound_stem=5)
    activate_keyword_gate_tables(load_keyword_gate_tables(_project(tmp_path, gate_data=data)))
    vocabulary = gate._vocabulary()
    assert "nummer" in vocabulary.compound_tails  # Dutch "nummer" has six letters
    assert "zahl" not in vocabulary.compound_tails
    assert all(len(tail) >= 6 for tail in vocabulary.compound_tails)
    assert vocabulary.min_compound_stem == 5


def test_every_table_language_is_read_by_the_gate(restore_tables: None) -> None:
    vocabulary = gate._vocabulary()
    assert "kapitel" in vocabulary.index_heads and "về" in vocabulary.exact_prepositions
    assert tuple(active_keyword_gate_tables().languages) == tuple(
        active_keyword_gate_tables().subject_prepositions
    )


def test_a_configured_reference_window_decides_the_weak_noun_check(
    tmp_path: Path, restore_tables: None
) -> None:
    text = "trang của trái"
    assert _raw_refuses(text)
    data = _gate_data()
    data["reference_safety"]["window"] = 1
    activate_keyword_gate_tables(load_keyword_gate_tables(_project(tmp_path, gate_data=data)))
    assert not _raw_refuses(text)


def test_configured_retrieval_minima_decide_the_plural_strip(
    tmp_path: Path, restore_tables: None
) -> None:
    assert _words("cats") == frozenset({"cat"})
    data = _gate_data()
    data["retrieval"]["min_plural_word"] = 4
    activate_keyword_gate_tables(load_keyword_gate_tables(_project(tmp_path, gate_data=data)))
    assert _words("cats") == frozenset({"cats"})


# F1: disabling a language only makes a check stricter ---------------------------------------


def test_a_disabled_numeral_language_is_still_read_but_leaves_the_count_unverified(
    restore_tables: None,
) -> None:
    for text in ("zwei Katzen", "deux chats"):
        reading = read_word_numerals(text)
        assert reading.values == (2,) and reading.complete
    activate_numeral_languages(NumeralLanguages(enabled_languages=("fr",), digest="test"))
    german = read_word_numerals("zwei Katzen")
    assert german.values == (2,) and not german.complete
    french = read_word_numerals("deux chats")
    assert french.values == (2,) and french.complete
    activate_numeral_languages(NumeralLanguages(enabled_languages=("de",), digest="test"))
    assert read_word_numerals("zwei Katzen").complete
    assert not read_word_numerals("deux chats").complete


@pytest.mark.parametrize(
    ("text", "disabled"),
    [("แมว สอง ตัว", "th"), ("고양이 세 마리", "ko"), ("ねこ ふたり", "ja")],
)
def test_a_disabled_character_script_reader_still_finds_its_value_and_is_incomplete(
    restore_tables: None, text: str, disabled: str
) -> None:
    full = read_word_numerals(text)
    assert full.values and full.complete
    others = tuple(code for code in sorted(KNOWN_READERS) if code != disabled)
    activate_numeral_languages(NumeralLanguages(enabled_languages=others, digest="test"))
    reading = read_word_numerals(text)
    assert reading.values == full.values and not reading.complete


_PHRASES = (
    "zwei Katzen",
    "deux chats",
    "dos gatos",
    "tre gatti",
    "dois gatos",
    "два кота",
    "dua kucing",
    "hai con mèo",
    "แมว สอง ตัว",
    "고양이 세 마리",
    "ねこ ふたり",
    "treinta y uno",
    "soixante et onze",
    "einundzwanzig",
    "uno",
    "Dutzend Katzen",
    "two cats",
    "cat",
    "二打",
)


@settings(max_examples=150)
@given(
    enabled=st.sets(st.sampled_from(sorted(KNOWN_READERS)), min_size=1),
    parts=st.lists(st.sampled_from(_PHRASES), min_size=1, max_size=3),
)
def test_property_a_complete_reading_under_any_enabled_subset_is_complete_with_all_enabled(
    enabled: set[str], parts: list[str]
) -> None:
    """Invariant: disabling a language never turns an unverified reading into a verified one."""

    text = " ".join(parts)
    original = active_numeral_languages(KNOWN_READERS)
    try:
        activate_numeral_languages(
            NumeralLanguages(enabled_languages=tuple(sorted(KNOWN_READERS)), digest="all")
        )
        everything = read_word_numerals(text)
        activate_numeral_languages(
            NumeralLanguages(enabled_languages=tuple(sorted(enabled)), digest="subset")
        )
        subset = read_word_numerals(text)
    finally:
        activate_numeral_languages(original)
    assert sorted(subset.values) == sorted(everything.values)
    if subset.complete:
        assert everything.complete


def _vocabulary_for(tables: KeywordGateTables) -> tuple[frozenset[Any], ...]:
    activate_keyword_gate_tables(tables)
    vocabulary = gate._vocabulary()
    return (
        vocabulary.index_heads,
        vocabulary.exact_index_heads,
        vocabulary.head_pairs,
        vocabulary.compound_tails,
        vocabulary.exact_compound_tails,
        vocabulary.prepositions,
        vocabulary.exact_prepositions,
    )


@settings(max_examples=60)
@given(languages=st.sets(st.sampled_from(("es", "de", "fr", "it", "nl", "id", "vi"))))
def test_property_the_gate_vocabulary_is_exactly_the_union_of_the_table_rows(
    languages: set[str],
) -> None:
    """Invariant: the vetoes follow the rows alone (no switch), and a row only adds words."""

    original = active_keyword_gate_tables()
    keep = ("en", *(language for language in original.languages if language in languages))
    try:
        subset_tables = dataclasses.replace(
            original,
            languages=keep,
            compound_languages=tuple(c for c in original.compound_languages if c in keep),
            index_concepts={
                name: {language: row[language] for language in keep}
                for name, row in original.index_concepts.items()
            },
            subject_prepositions={
                language: original.subject_prepositions[language] for language in keep
            },
        )
        subset = _vocabulary_for(subset_tables)
        everything = _vocabulary_for(original)
    finally:
        activate_keyword_gate_tables(original)
    for part, whole in zip(subset, everything, strict=True):
        assert part <= whole


@settings(max_examples=40)
@given(enabled=st.sets(st.sampled_from(sorted(KNOWN_READERS)), min_size=1))
def test_property_no_numeral_language_switch_changes_a_gate_veto(enabled: set[str]) -> None:
    forms = [
        form.text
        for row in active_keyword_gate_tables().index_concepts.values()
        for entry in row.values()
        for group in tables_module.parse_forms(entry)
        for form in group
        if " " not in form.text
    ]
    before = [gate._index_head(gate._tokens(word)[0]) for word in forms]
    original = active_numeral_languages(KNOWN_READERS)
    try:
        activate_numeral_languages(
            NumeralLanguages(enabled_languages=tuple(sorted(enabled)), digest="x")
        )
        after = [gate._index_head(gate._tokens(word)[0]) for word in forms]
    finally:
        activate_numeral_languages(original)
    assert before == after


# F2: a table edit changes the evidence identity ---------------------------------------------


def test_only_the_modules_that_read_a_table_bind_its_digest() -> None:
    assert language_data_binding_bytes(["flux2_image_backend.py"]) == b""
    numerals = language_data_binding_bytes(["count_numerals.py"])
    gate_bytes = language_data_binding_bytes(["auto_reference_safety.py"])
    assert numerals and gate_bytes and numerals != gate_bytes
    both = language_data_binding_bytes(["count_numerals.py", "auto_reference_safety.py"])
    # Joined in label order: "language-data/keyword_gate" sorts before "language-data/numerals".
    assert both == gate_bytes + numerals


def _identities(table_root: Path) -> dict[str, str]:
    """Every evidence identity whose code reads the tables, computed for ``table_root``."""

    configure_language_data_root(table_root)
    closure = wp8_evaluation.implementation_closure(table_root)
    return {
        "flux2_private_http": flux2_private_http.implementation_sha256(),
        "gemini_reference_smoke": gemini_reference_smoke._implementation_hash(),
        "images_edit_served_evidence": images_edit_served_evidence.implementation_sha256(
            images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES
        ),
        "qwen21_qualification": qwen21_qualification._files_sha256(
            qwen21_qualification.HTTP_IMPLEMENTATION_FILES
        ),
        "image_generation": image_generation.implementation_digest(),
        "placement": reviewed_placement.placement_implementation_sha256(),
        "wp8_closure": json.dumps(closure, sort_keys=True),
    }


@pytest.mark.parametrize("which", ["numerals", "gate"])
def test_a_table_edit_changes_every_implementation_identity(tmp_path: Path, which: str) -> None:
    base = _project(tmp_path / "base")
    before = _identities(base)
    gate_data, numeral_data = _gate_data(), _numeral_data()
    if which == "gate":
        gate_data["gate"]["window"] = 3
    else:
        numeral_data["enabled_languages"] = ["de"]
    edited = _project(tmp_path / "edited", gate_data=gate_data, numeral_data=numeral_data)
    after = _identities(edited)
    assert set(before) == set(after) and len(after) == 7
    unchanged = [name for name in before if before[name] == after[name]]
    assert not unchanged, unchanged
    assert _identities(base) == before
    # The wp8 closure hashes the file bytes, which differ in formatting from the committed file.
    committed = _identities(REPO_ROOT)
    assert {k: v for k, v in committed.items() if k != "wp8_closure"} == {
        k: v for k, v in before.items() if k != "wp8_closure"
    }


def test_the_wp8_closure_hashes_the_language_files_and_records_a_missing_one_as_null(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path)
    closure = wp8_evaluation.implementation_closure(root)
    for relative in (KEYWORD_GATE_RELATIVE_PATH, NUMERALS_RELATIVE_PATH):
        expected = hashlib.sha256((root / relative).read_bytes()).hexdigest()
        assert closure[relative.as_posix()] == expected
    (root / NUMERALS_RELATIVE_PATH).unlink()
    assert wp8_evaluation.implementation_closure(root)[NUMERALS_RELATIVE_PATH.as_posix()] is None


def test_the_wp8_closure_refuses_a_linked_language_file(tmp_path: Path) -> None:
    root = _project(tmp_path)
    real = root / "real.json"
    (root / NUMERALS_RELATIVE_PATH).replace(real)
    try:
        os.symlink(real, root / NUMERALS_RELATIVE_PATH)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    with pytest.raises(wp8_evaluation.WP8EvaluationError, match="must not be links"):
        wp8_evaluation.implementation_closure(root)


def test_an_unconfigured_root_stops_every_table_reading_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tables_module, "_ROOT", None)
    monkeypatch.setattr(tables_module, "_KEYWORD_GATE", None)
    monkeypatch.setattr(tables_module, "_NUMERALS", None)
    for identity in (
        image_generation.implementation_digest,
        reviewed_placement.placement_implementation_sha256,
    ):
        with pytest.raises(LanguageTablesError, match="not configured"):
            identity()


# N3 / N2: a second root, and the entry points that name the root ---------------------------


def test_a_second_root_replaces_the_first_roots_tables(tmp_path: Path) -> None:
    numeral_data = {**_numeral_data(), "enabled_languages": ["de"]}
    other = _project(tmp_path / "other", numeral_data=numeral_data)
    first = active_numeral_languages(KNOWN_READERS)
    configure_language_data_root(other)
    second = active_numeral_languages(KNOWN_READERS)
    assert second.enabled_languages == ("de",) and second.digest != first.digest
    configure_language_data_root(REPO_ROOT)
    assert active_numeral_languages(KNOWN_READERS).digest == first.digest


def test_a_second_root_without_table_files_stops_every_table_read_instead_of_keeping_the_first(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Root A holds its tables (and they are loaded); root B has none.
    assert active_keyword_gate_tables() and active_numeral_languages(KNOWN_READERS)
    empty = tmp_path / "empty"
    (empty / "configs").mkdir(parents=True)
    shutil.copy(REPO_ROOT / "configs" / "dev.yaml", empty / "configs" / "dev.yaml")
    with caplog.at_level("WARNING", logger=tables_module.__name__):
        # Loading a profile never reads a table, so it still works from the table-less root.
        assert config.load_runtime_settings("configs/dev.yaml", empty).settings is not None
    assert "language_data_root_dropped" in caplog.text and str(empty) in caplog.text
    for read in (
        active_keyword_gate_tables,
        lambda: active_numeral_languages(KNOWN_READERS),
        lambda: read_word_numerals("two cats"),
        lambda: language_data_binding_bytes(["count_numerals.py"]),
        image_generation.implementation_digest,
    ):
        with pytest.raises(LanguageTablesError, match="not configured"):
            read()


def _loadable_project(tmp_path: Path) -> Path:
    """A project root holding its own language files and a copy of the dev profile."""

    root = _project(tmp_path, numeral_data={**_numeral_data(), "enabled_languages": ["de"]})
    shutil.copy(REPO_ROOT / "configs" / "dev.yaml", root / "configs" / "dev.yaml")
    return root


def test_load_runtime_settings_names_the_language_root_of_the_project_it_loads(
    tmp_path: Path,
) -> None:
    root = _loadable_project(tmp_path)
    assert language_data_root() == REPO_ROOT.resolve()
    config.load_runtime_settings("configs/dev.yaml", root)
    assert language_data_root() == root.resolve()
    assert active_numeral_languages(KNOWN_READERS).enabled_languages == ("de",)


def test_the_cli_names_the_language_root_of_its_project_root_before_a_command_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _loadable_project(tmp_path)
    seen: list[Path] = []

    def doctor(project_root: Path, config_path: Path) -> int:
        seen.append(language_data_root())
        return 0

    monkeypatch.setattr(cli, "_doctor", doctor)
    assert cli.main(["doctor", "--project-root", str(root)]) == 0
    assert seen == [root.resolve()]
