"""Unit tests of the hidden-default scan (G9a, gate 3): what it finds and what it ignores."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support import config_default_scan as scan


def test_named_default_witness_keeps_the_complete_expression() -> None:
    value = "x" * 150 + "-last-entry"
    rows = scan.scan_module(f"DEFAULT_VALUES = ({value!r},)", "fixture.py", with_fields=False)
    assert [row.default for row in rows] == [f"({value!r},)"]


def kinds(source: str, *, fields: bool = True) -> list[tuple[str, str]]:
    return [
        (row.kind, f"{row.scope}.{row.field}")
        for row in scan.scan_module(source, "m.py", with_fields=fields)
    ]


def klass(body: str, tail: str = "") -> str:
    """A class with one ``exclude_if`` field, optionally preceded by a helper function."""

    field = "    x: int | None = Field(default=None, exclude_if=" + body + ")\n"
    return tail + "class A(M):\n" + field


def test_a_default_name_is_found_at_module_level_only() -> None:
    assert kinds("DEFAULT_X = 1\n_DEFAULT_Y: int = 2\nOTHER = 3") == [
        ("default-name", "<module>.DEFAULT_X"),
        ("default-name", "<module>._DEFAULT_Y"),
    ]
    assert kinds("def f():\n    DEFAULT_X = 1\n") == []


@pytest.mark.parametrize(
    "predicate",
    [
        "lambda value: value is None",
        "lambda v: v is None",
        "lambda value: not value",
        "lambda value: value is False",
    ],
)
def test_a_pure_absence_predicate_is_not_a_hidden_default(predicate: str) -> None:
    assert kinds(klass(predicate)) == []


@pytest.mark.parametrize(
    "predicate",
    [
        "lambda value: value == DEFAULT",
        "lambda value: value == 0",
        "lambda value: value is None or value.mode == 'off'",
        "lambda value, other: value is None",
        "lambda value: other is None",
        "lambda value: -value",
        "lambda value: not other",
    ],
)
def test_a_predicate_that_compares_with_a_value_is_found(predicate: str) -> None:
    assert kinds(klass(predicate)) == [("exclude-if", "A.-")]


def test_a_named_predicate_is_read_through_its_definition() -> None:
    pure = "def omit(value):\n    '''doc'''\n    return value is None\n"
    impure = "def omit(value):\n    return value is None or value.mode == 'off'\n"
    assert kinds(klass("omit", pure)) == []
    assert kinds(klass("omit", impure)) == [("exclude-if", "A.-")]
    assert kinds(klass("elsewhere")) == [("exclude-if", "A.-")]


@pytest.mark.parametrize(
    "declaration",
    [
        "x: int = 5",
        "x: str = Field(default='a')",
        "x: bool = False",
        "x: bool = Field(default=True)",
        "x: T = T()",
        "x: T = Field(default_factory=make)",
    ],
)
def test_a_material_field_default_is_found(declaration: str) -> None:
    assert kinds(f"class A(M):\n    {declaration}\n") == [("field-default", "A.x")]


@pytest.mark.parametrize(
    "declaration",
    [
        "x: int | None = None",
        "x: tuple[int, ...] = ()",
        "x: dict[str, int] = Field(default_factory=dict)",
        "x: tuple[int, ...] = Field(default=(), max_length=4)",
        "x: int = Field(ge=0)",
        "x: int",
        "LIMIT: ClassVar[int] = 5",
        "X_LIMIT: int = 5",
    ],
)
def test_an_absence_marker_or_a_required_field_is_not_a_default(declaration: str) -> None:
    assert kinds(f"class A(M):\n    {declaration}\n") == []


def test_fields_are_read_only_where_the_scan_is_told_to() -> None:
    assert kinds("class A(M):\n    x: int = 5\n", fields=False) == []


def values(source: str) -> list[str]:
    """Field defaults found in the mode every module outside ``config.py`` is read in (G9b)."""

    return [
        f"{row.scope}.{row.field}"
        for row in scan.scan_module(source, "m.py", with_fields="values")
        if row.kind == "field-default"
    ]


@pytest.mark.parametrize(
    "declaration",
    [
        "x: float = 600.0",
        "x: int = 4 * 1024 * 1024",
        "x: int = 1 << 20",
        "x: str = 'runtime_default'",
        "x: tuple[str, ...] = ('text',)",
        "x: int = Field(default=64, ge=1)",
        "x: float = -0.5",
        "x: int = Field(64)",
    ],
)
def test_a_literal_choice_outside_the_profile_models_is_found(declaration: str) -> None:
    assert values(f"class A:\n    {declaration}\n") == ["A.x"]


@pytest.mark.parametrize(
    "declaration",
    [
        "x: bool = True",
        "x: int = 0",
        "x: int = 1",
        "x: float = 0.0",
        "x: int = -1",
        "x: str = ''",
        "x: int | None = None",
        "x: T = T()",
        "x: T = Field(default_factory=make)",
        "x: str = VERSION",
        "x: float = limit * 2",
        "x: tuple[int, ...] = ()",
        "x: tuple[str, ...] = ('a', NAME)",
        "LIMIT: int = 600",
    ],
)
def test_a_structural_or_named_default_is_not_a_choice_outside_the_profile_models(
    declaration: str,
) -> None:
    assert values(f"class A:\n    {declaration}\n") == []


def test_every_module_of_the_package_is_read_for_field_defaults(tmp_path: Path) -> None:
    package = tmp_path / "image_correction"
    package.mkdir()
    (package / "config.py").write_text("class A:\n    x: bool = True\n", encoding="utf-8")
    (package / "other.py").write_text(
        "class B:\n    y: float = 600.0\n    z: bool = True\n", encoding="utf-8"
    )
    found = scan.scan(tmp_path)
    assert {(row.file, row.field) for row in found} == {
        ("image_correction/config.py", "x"),
        ("image_correction/other.py", "y"),
    }


def test_a_repeated_shape_gets_an_ordinal() -> None:
    rows = scan.scan_module(
        "class A(M):\n    a: int = Field(default=None, exclude_if=lambda v: v == 0)\n"
        "    b: int = Field(default=None, exclude_if=lambda v: v == 0)\n",
        "m.py",
        with_fields=False,
    )
    assert [row.key for row in rows] == [
        "exclude-if::m.py::A::-",
        "exclude-if::m.py::A::-#2",
    ]
