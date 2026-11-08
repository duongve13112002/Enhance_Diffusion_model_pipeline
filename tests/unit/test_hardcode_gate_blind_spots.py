"""Regression/property checks for the four T-LMF-HARDCODE-GATES blind spots."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.support import (
    ceiling_compare_scan,
    config_default_scan,
    language_table_scan,
    literal_table_scan,
)
from tests.support.runtime_scan_scope import relative_name, source_files


@pytest.mark.parametrize(
    "statement",
    [
        "FOLD = str.maketrans({'đ': 'd'})",
        "FOLD = {'đ': 'd'}",
        "LANGUAGES = frozenset({'en'})",
        "SCRIPTS = {'LATIN', 'CYRILLIC', 'GREEK'}",
        "class C:\n    LANGUAGES = ('vi',)",
        "def fold():\n    letters = str.maketrans({'ø': 'o'})",
        "def fold(text):\n    return text.translate(str.maketrans({0x111: 0x64}))",
        "if enabled:\n    LANGUAGES = {'vi'}",
    ],
)
def test_small_linguistic_tables_are_visible(statement: str) -> None:
    assert language_table_scan.scan_module(statement, "example.py")


@given(st.characters(categories=("Ll", "Lu", "Lo")))
def test_a_single_letter_translation_never_escapes(letter: str) -> None:
    source = f"FOLD = str.maketrans({{{letter!r}: 'x'}})"
    assert language_table_scan.scan_module(source, "example.py")


@pytest.mark.parametrize("operation", ["min", "max"])
@pytest.mark.parametrize("limit", ["2", "64", "1 << 20", "LIMIT", "LIMIT - 1"])
def test_clamps_find_literal_and_named_bounds(operation: str, limit: str) -> None:
    source = f"LIMIT = 2\nvalue = {operation}(configured, {limit})"
    assert ceiling_compare_scan.scan_module(source)


@given(st.integers(min_value=-10000, max_value=10000))
def test_every_numeric_clamp_is_inventoried(limit: int) -> None:
    assert ceiling_compare_scan.scan_module(f"value = min(configured, {limit})")


def test_variable_arithmetic_is_not_mistaken_for_a_source_limit() -> None:
    assert not ceiling_compare_scan.scan_module("value = min(configured, remaining)")


def test_qualified_builtin_clamps_are_visible() -> None:
    assert ceiling_compare_scan.scan_module("value = builtins.min(configured, 2)")


def test_scripts_share_the_runtime_scope(tmp_path: Path) -> None:
    source = tmp_path / "src"
    package = source / "image_correction"
    scripts = tmp_path / "scripts"
    package.mkdir(parents=True)
    scripts.mkdir()
    app = package / "entry.py"
    operator = scripts / "operator.py"
    app.write_text("LANGUAGES = {'vi'}\n", encoding="utf-8")
    operator.write_text(
        "LIMIT = 9\nx = min(configured, LIMIT)\nLANGUAGES = {'en'}\n", encoding="utf-8"
    )
    assert set(source_files(source)) == {app, operator}
    assert relative_name(app, source) == "image_correction/entry.py"
    assert relative_name(operator, source) == "scripts/operator.py"
    assert ("scripts/operator.py", "LIMIT=9") in ceiling_compare_scan.scan(source)
    assert {row.file for row in language_table_scan.scan_language_tables(tmp_path)} == {
        "src/image_correction/entry.py",
        "scripts/operator.py",
    }
    assert operator in literal_table_scan.source_files(source)
    assert operator in config_default_scan.source_files(source)


@pytest.mark.parametrize(
    "source",
    [
        "def memory(timeout=10.0): pass",
        "parser.add_argument('--concurrency', default=4)",
        "probe.settimeout(1.0)",
        "time.sleep(0.5)",
    ],
)
def test_script_operational_defaults_and_timing_literals_are_visible(source: str) -> None:
    assert config_default_scan.scan_module(source, "scripts/operator.py", with_fields="values")
