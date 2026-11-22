"""Unit tests of the ceiling comparison scan (G9a, gate 4): what it finds and what it ignores."""

from __future__ import annotations

import pytest

from tests.support import ceiling_compare_scan as scan


def found(source: str) -> list[str]:
    return scan.scan_module(source)


@pytest.mark.parametrize(
    "source",
    [
        "if value > 600: pass",
        "if 2 <= slots <= 16: pass",
        "if len(images) > 66: pass",
        "if x < 3: pass",
        "if 3 > x: pass",
        "while inspected < 64: pass",
        "if seed <= 2 ** 63 - 1: pass",
        "if ratio > 0.5: pass",
        "if t <= -5: pass",
        "if a < 1_000_000: pass",
    ],
)
def test_a_chosen_literal_limit_is_found(source: str) -> None:
    assert len(found(source)) == 1


@pytest.mark.parametrize(
    "source",
    [
        "if x < 0: pass",
        "if x > 1: pass",
        "if x >= -1: pass",
        "if x < 2: pass",
        "if x > 0.0: pass",
        "if x <= 1.0: pass",
        "if x == 600: pass",
        "if x != 16: pass",
        "if x in (1, 2, 300): pass",
        "if a < b: pass",
        "if a < LIMIT: pass",
        "if value > True: pass",
        "if value > 'abc': pass",
    ],
)
def test_a_structural_or_unordered_comparison_is_ignored(source: str) -> None:
    assert found(source) == []


def test_the_constant_folding_is_bounded() -> None:
    assert found("if x > 10 ** 99999: pass") == []
    assert found("if x > 7 // 0: pass") == []
    assert found("if x > 2 ** 8: pass") == ["x > 2 ** 8"]


def test_every_comparison_node_counts_once() -> None:
    assert scan.scan_modules([("a.py", "ok = 5 < x < 9 and y > 100")]) == {
        ("a.py", "5 < x < 9"): 1,
        ("a.py", "y > 100"): 1,
    }


def test_the_same_text_in_one_file_is_a_multiset() -> None:
    sites = scan.scan_modules([("a.py", "if x > 600: pass\nif x > 600: pass")])
    assert sites[("a.py", "x > 600")] == 2


def test_a_named_constant_limit_is_found_once_per_file() -> None:
    source = "MAX_BYTES = 4096\nif len(raw) > MAX_BYTES: pass\nif len(other) >= MAX_BYTES: pass\n"
    assert found(source) == ["MAX_BYTES=4096"]


def test_a_named_constant_folds_from_earlier_constants_and_shifts() -> None:
    source = "BASE = 1 << 20\nLIMIT = BASE * 4\nif len(raw) > LIMIT: pass\n"
    assert found(source) == ["LIMIT=4194304"]


def test_a_shift_that_python_cannot_evaluate_is_not_a_constant_and_does_not_raise() -> None:
    source = (
        "NEG = 1 << -1\nBIG = 1 << 100000\nFLT = 1.5 << 2\nif n > NEG or n > BIG or n > FLT: pass\n"
    )
    assert found(source) == []


def test_a_constant_defined_in_another_module_is_found_through_the_package_table() -> None:
    sites = scan.scan_modules(
        [
            ("a.py", "MAX_ITEMS = 64\n"),
            ("b.py", "from a import MAX_ITEMS\nif n > MAX_ITEMS: pass\n"),
        ]
    )
    assert sites == {("b.py", "MAX_ITEMS=64"): 1}


def test_a_name_that_two_modules_define_differently_lists_every_value() -> None:
    sites = scan.scan_modules(
        [("a.py", "MAX_ITEMS = 64\nif n > MAX_ITEMS: pass\n"), ("b.py", "MAX_ITEMS = 8\n")]
    )
    assert sites == {("a.py", "MAX_ITEMS=8|64"): 1}


def test_an_attribute_and_a_class_level_constant_count() -> None:
    source = "class A:\n    MAX_ROWS = 100\nif n > A.MAX_ROWS: pass\n"
    assert found(source) == ["MAX_ROWS=100"]


@pytest.mark.parametrize(
    "source",
    [
        "LIMIT = 1\nif x > LIMIT: pass",
        "LIMIT = 0\nif x > LIMIT: pass",
        "LIMIT = 2\nif x > LIMIT: pass",
        "LIMIT = 1.0\nif x <= LIMIT: pass",
        "limit = 600\nif x > limit: pass",
        "def f():\n    LIMIT = 600\nif x > OTHER: pass",
        "LIMIT = compute()\nif x > LIMIT: pass",
        "LIMIT = 600\nif x == LIMIT: pass",
        "LIMIT = 600\nif x > LIMIT(3): pass",
    ],
)
def test_a_structural_local_unknown_or_unordered_named_comparison_is_ignored(
    source: str,
) -> None:
    assert found(source) == []
