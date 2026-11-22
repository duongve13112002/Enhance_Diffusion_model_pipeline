"""Focused tests of the ``le=`` cap scanner behind the ratchet (R3-CONFIG-CLEANUP, A0)."""

from __future__ import annotations

import textwrap
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from tests.support import le_cap_scan as scan

SOURCE = textwrap.dedent(
    """
    from typing import Annotated
    from pydantic import BaseModel, Field

    Port = Annotated[int, Field(ge=1, le=65535)]

    class Settings(BaseModel):
        timeout: float = Field(gt=0, le=600)
        retries: int = Field(ge=0, le=5)
        other: int = Field(ge=0, le=5)

        class Inner(BaseModel):
            timeout: float = Field(gt=0, le=600)

    def route(limit: Annotated[int, Query(ge=1, le=MAX)] = 1) -> None:
        pass

    class NoCap(BaseModel):
        value: int = Field(ge=0, lt=5)
    """
)


def _tree(root: Path, text: str, name: str = "module.py") -> Path:
    package = root / "image_correction"
    package.mkdir(parents=True, exist_ok=True)
    (package / name).write_text(text, encoding="utf-8")
    return root


def test_scan_finds_fields_aliases_arguments_and_nested_scopes(tmp_path: Path) -> None:
    caps = scan.scan(_tree(tmp_path, SOURCE))
    found = {(cap.scope, cap.field, cap.value, cap.bounds) for cap in caps}
    assert found == {
        ("<module>", "Port", "65535", "ge=1"),
        ("Settings", "timeout", "600", "gt=0"),
        ("Settings", "retries", "5", "ge=0"),
        ("Settings", "other", "5", "ge=0"),
        ("Settings.Inner", "timeout", "600", "gt=0"),
        ("route", "limit", "MAX", "ge=1"),
    }
    assert all(cap.file == "image_correction/module.py" for cap in caps)


def test_identical_rows_get_an_ordinal_and_keys_are_unique(tmp_path: Path) -> None:
    text = textwrap.dedent(
        """
        class A:
            x: int = Field(le=3)
            x: int = Field(le=3)
        """
    )
    keys = [cap.key for cap in scan.scan(_tree(tmp_path, text))]
    assert keys == [
        "image_correction/module.py::A::x::3",
        "image_correction/module.py::A::x::3#2",
    ]


def test_length_bound_is_inventoried_beside_other_keywords(tmp_path: Path) -> None:
    text = "class A:\n    x: int = Field(ge=0, lt=5, lte=5, max_length=5)\n"
    assert [row.value for row in scan.scan(_tree(tmp_path, text))] == ["max_length=5"]


def test_maximum_keyword_and_positional_le_are_caps(tmp_path: Path) -> None:
    text = textwrap.dedent(
        """
        from typing import Annotated
        import annotated_types
        from annotated_types import Interval, Le

        def parse(data):
            minutes = _positive_int(data["m"], "m", maximum=1000)
            return minutes

        Port = Annotated[int, annotated_types.Le(65535)]
        Small = Annotated[int, Le(5)]
        Keyword = Annotated[int, Le(le=7)]
        Both = Annotated[int, Interval(ge=1, le=9)]
        Lower = Annotated[int, annotated_types.Lt(5)]
        """
    )
    found = {(cap.scope, cap.field, cap.value) for cap in scan.scan(_tree(tmp_path, text))}
    assert found == {
        ("parse", "minutes", "maximum=1000"),
        ("<module>", "Port", "Le(65535)"),
        ("<module>", "Small", "Le(5)"),
        ("<module>", "Keyword", "7"),
        ("<module>", "Both", "9"),
    }


def test_pydantic_field_has_no_positional_bound() -> None:
    # Field(5, ...) sets the default, never a bound: only ``default`` is positional (pydantic 2).
    import inspect

    from pydantic import Field

    positional = [
        p.name
        for p in inspect.signature(Field).parameters.values()
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
    ]
    assert positional == ["default"]


def test_modules_are_scanned_in_a_stable_order(tmp_path: Path) -> None:
    _tree(tmp_path, "class B:\n    x: int = Field(le=1)\n", "b.py")
    _tree(tmp_path, "class A:\n    x: int = Field(le=2)\n", "a.py")
    assert [cap.file for cap in scan.scan(tmp_path)] == [
        "image_correction/a.py",
        "image_correction/b.py",
    ]


@given(
    shift=st.integers(min_value=0, max_value=200),
    comment=st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc")), max_size=40),
)
def test_keys_do_not_depend_on_line_numbers_or_comments(shift: int, comment: str) -> None:
    baseline = scan.scan_modules([("image_correction/module.py", SOURCE)])
    padded = "\n" * shift + "# " + comment.replace("\n", " ").replace("\r", " ") + "\n" + SOURCE
    shifted = scan.scan_modules([("image_correction/module.py", padded)])
    assert [cap.key for cap in baseline] == [cap.key for cap in shifted]
    assert len({cap.key for cap in baseline}) == len(baseline)
