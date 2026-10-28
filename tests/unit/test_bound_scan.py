"""Focused tests of the bound scanner behind the bound-scope ratchet (R3-RESIDUAL-P3, item 4)."""

from __future__ import annotations

import textwrap

from tests.support import bound_scan as scan

SOURCE = textwrap.dedent(
    """
    from typing import Annotated
    import annotated_types
    from annotated_types import Le, Lt
    from pydantic import Field

    Port = Annotated[int, Le(65535)]
    Edge = Annotated[int, annotated_types.Lt(10)]
    Both = Annotated[int, Field(le=5, lt=6)]

    def parse(data):
        window = _positive_int(data["w"], "w", maximum=600)
        return window

    class Settings:
        retries: int = Field(default=3, ge=0)
    """
)


def _found(kind: str) -> set[tuple[str, str, str]]:
    return {
        (bound.field, bound.keyword, bound.value)
        for bound in scan.scan_modules(kind, [("scripts/module.py", SOURCE)])
    }


def test_scripts_cap_reads_keywords_maximum_and_positional_bounds() -> None:
    assert _found("scripts-cap") == {
        ("Port", "Le", "65535"),
        ("Edge", "Lt", "10"),
        ("Both", "le", "5"),
        ("Both", "lt", "6"),
        ("window", "maximum", "600"),
    }


def test_src_lt_reads_lt_keyword_and_positional_lt_only() -> None:
    assert _found("src-lt") == {("Edge", "Lt", "10"), ("Both", "lt", "6")}


def test_default_number_is_unchanged() -> None:
    assert _found("default-number") == {("retries", "default", "3")}


def test_keys_carry_the_keyword_so_spellings_never_collide() -> None:
    keys = [
        bound.key for bound in scan.scan_modules("scripts-cap", [("scripts/module.py", SOURCE)])
    ]
    assert len(keys) == len(set(keys))
    assert "scripts-cap::scripts/module.py::<module>::Port::Le=65535" in keys
