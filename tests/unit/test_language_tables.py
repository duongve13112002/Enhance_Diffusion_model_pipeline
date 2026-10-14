"""R-255: the language data files are validated, refused when wrong, and actually used."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from image_correction import generation_keyword_gate as gate
from image_correction.auto_reference_safety import _raw_refuses
from image_correction.count_numerals import WORD_READERS, read_word_numerals
from image_correction.generation_retrieval import _words
from image_correction.language_tables import (
    KEYWORD_GATE_FILE,
    NUMERALS_FILE,
    LanguageTablesError,
    NumeralLanguages,
    activate_keyword_gate_tables,
    activate_numeral_languages,
    active_keyword_gate_tables,
    active_numeral_languages,
    load_keyword_gate_tables,
    load_numeral_languages,
)

KNOWN_READERS = frozenset(WORD_READERS)


def _gate_data() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(KEYWORD_GATE_FILE.read_text(encoding="utf-8"))
    return data


def _write(tmp_path: Path, data: object, name: str = "tables.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def restore_tables() -> Iterator[None]:
    gate_tables = active_keyword_gate_tables()
    numerals = active_numeral_languages(KNOWN_READERS)
    yield
    activate_keyword_gate_tables(gate_tables)
    activate_numeral_languages(numerals)


def test_committed_files_carry_the_values_that_were_built_into_the_source() -> None:
    tables = load_keyword_gate_tables()
    assert tables.enabled_languages == ("en", "es", "de", "fr", "it", "nl", "id", "vi")
    assert (tables.window, tables.head_reach, tables.head_after) == (2, 4, 2)
    assert (tables.min_compound_tail, tables.min_compound_stem) == (4, 3)
    assert tables.compound_languages == ("de", "nl")
    assert tables.reference_window == 2
    assert (tables.min_plural_word, tables.min_affix_word) == (3, 3)
    numerals = load_numeral_languages(KNOWN_READERS)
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
    lambda d: d.update(enabled_languages=[]),
    lambda d: d.update(enabled_languages=["en", "en"]),
    lambda d: d.update(enabled_languages=["EN"]),
    lambda d: d.update(enabled_languages=["en", "xx"]),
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
        load_keyword_gate_tables(_write(tmp_path, data))


def test_keyword_gate_tables_refuse_a_missing_duplicate_or_foreign_file(tmp_path: Path) -> None:
    with pytest.raises(LanguageTablesError, match="unreadable"):
        load_keyword_gate_tables(tmp_path / "absent.json")
    duplicated = tmp_path / "dup.json"
    duplicated.write_text('{"schema": "a", "schema": "b"}', encoding="utf-8")
    with pytest.raises(LanguageTablesError, match="repeats a key"):
        load_keyword_gate_tables(duplicated)
    broken = tmp_path / "broken.json"
    broken.write_text("[1, 2", encoding="utf-8")
    with pytest.raises(LanguageTablesError, match="not valid JSON"):
        load_keyword_gate_tables(broken)
    with pytest.raises(LanguageTablesError, match="JSON object"):
        load_keyword_gate_tables(_write(tmp_path, [1]))


@pytest.mark.parametrize(
    "data",
    [
        {"schema": "numeral-languages-v1"},
        {"schema": "numeral-languages-v1", "enabled_languages": []},
        {"schema": "numeral-languages-v1", "enabled_languages": ["de", "xx"]},
        {"schema": "numeral-languages-v1", "enabled_languages": ["en"]},
        {"schema": "other", "enabled_languages": ["de"]},
        {"schema": "numeral-languages-v1", "enabled_languages": ["de"], "extra": 1},
    ],
)
def test_numeral_languages_refuse_a_missing_unknown_or_unreadable_language(
    tmp_path: Path, data: dict[str, Any]
) -> None:
    with pytest.raises(LanguageTablesError):
        load_numeral_languages(KNOWN_READERS, _write(tmp_path, data))


def test_numeral_file_is_the_committed_one() -> None:
    assert NUMERALS_FILE.is_file()


def test_a_configured_head_reach_decides_how_far_the_veto_looks(
    tmp_path: Path, restore_tables: None
) -> None:
    text = "a b c d e f g h i"
    words = gate._tokens(text)
    assert gate._head_scope(words, 6)[:2] == (2, 9)
    data = _gate_data()
    data["gate"].update(head_reach=1, head_after=0)
    activate_keyword_gate_tables(load_keyword_gate_tables(_write(tmp_path, data)))
    assert gate._head_scope(words, 6)[:2] == (5, 7)


def test_configured_compound_minima_and_languages_reach_the_head_vocabulary(
    tmp_path: Path, restore_tables: None
) -> None:
    assert "nummer" in gate._COMPOUND_TAILS
    data = _gate_data()
    data["gate"].update(compound_languages=["nl"], min_compound_tail=6, min_compound_stem=5)
    activate_keyword_gate_tables(load_keyword_gate_tables(_write(tmp_path, data)))
    assert "nummer" in gate._COMPOUND_TAILS  # Dutch "nummer" has six letters
    assert "zahl" not in gate._COMPOUND_TAILS
    assert all(len(tail) >= 6 for tail in gate._COMPOUND_TAILS)
    assert gate._MIN_COMPOUND_STEM == 5
    assert gate._COMPOUND_LANGUAGES == ("nl",)


def test_enabled_languages_select_the_index_heads_and_prepositions(
    tmp_path: Path, restore_tables: None
) -> None:
    assert "kapitel" in gate._INDEX_HEADS and "về" in gate._EXACT_PREPOSITIONS
    data = _gate_data()
    data["enabled_languages"] = ["en", "nl"]
    data["gate"]["compound_languages"] = ["nl"]
    activate_keyword_gate_tables(load_keyword_gate_tables(_write(tmp_path, data)))
    assert "chapter" in gate._INDEX_HEADS and "hoofdstuk" in gate._INDEX_HEADS
    assert "kapitel" not in gate._INDEX_HEADS
    assert "về" not in gate._EXACT_PREPOSITIONS


def test_a_configured_reference_window_decides_the_weak_noun_check(
    tmp_path: Path, restore_tables: None
) -> None:
    text = "trang của trái"
    assert _raw_refuses(text)
    data = _gate_data()
    data["reference_safety"]["window"] = 1
    activate_keyword_gate_tables(load_keyword_gate_tables(_write(tmp_path, data)))
    assert not _raw_refuses(text)


def test_configured_retrieval_minima_decide_the_plural_strip(
    tmp_path: Path, restore_tables: None
) -> None:
    assert _words("cats") == frozenset({"cat"})
    data = _gate_data()
    data["retrieval"]["min_plural_word"] = 4
    activate_keyword_gate_tables(load_keyword_gate_tables(_write(tmp_path, data)))
    assert _words("cats") == frozenset({"cats"})


def test_a_numeral_language_outside_the_enabled_set_stays_unread(restore_tables: None) -> None:
    assert read_word_numerals("zwei Katzen").values == (2,)
    assert read_word_numerals("deux chats").values == (2,)
    activate_numeral_languages(NumeralLanguages(enabled_languages=("fr",), digest="test"))
    assert read_word_numerals("zwei Katzen").values == ()
    assert read_word_numerals("deux chats").values == (2,)
    activate_numeral_languages(NumeralLanguages(enabled_languages=("de",), digest="test"))
    assert read_word_numerals("zwei Katzen").values == (2,)
    assert read_word_numerals("deux chats").values == ()
