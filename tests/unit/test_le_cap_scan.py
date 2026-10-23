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


def test_keyword_other_than_le_is_not_a_cap(tmp_path: Path) -> None:
    text = "class A:\n    x: int = Field(ge=0, lt=5, lte=5, max_length=5)\n"
    assert scan.scan(_tree(tmp_path, text)) == []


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
