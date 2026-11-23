"""Exercise the source witness checks on isolated, synthetic scanner inputs."""

from __future__ import annotations

import ast
import json
import os
import stat
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.support import language_table_scan, le_cap_scan
from tests.support import ratchet_witnesses as witness


@pytest.mark.parametrize(
    ("replacement", "error"),
    [
        ("LABELS = ('left', 'above')\n", "changed source witness"),
        ("LABELS = ('left', 'right')\nLABELS = ('left', 'right')\n", "missing source witness"),
    ],
)
def test_table_witness_binds_contents_and_all_assignments(
    tmp_path: Path, replacement: str, error: str
) -> None:
    copied = tmp_path / "snippet.py"
    source = "LABELS = ('left', 'right')\n"
    original = witness.table_witnesses(language_table_scan.scan_occurrences(source, copied.name))
    copied.write_text(replacement, encoding="utf-8")
    hits = language_table_scan.scan_occurrences(copied.read_text(encoding="utf-8"), copied.name)
    assert {hit.table.name for hit in hits} == {"LABELS"}
    assert {hit.table.entries for hit in hits} == {2}
    with pytest.raises(AssertionError, match=error):
        witness.assert_source_witnesses(witness.table_witnesses(hits), original)


def test_cap_witness_binds_an_imported_owner_under_the_same_key(tmp_path: Path) -> None:
    copied = tmp_path / "snippet.py"
    source = "from owner_a import take as read\ndata = read(max_bytes=12)\n"
    original = le_cap_scan.scan_modules([(copied.name, source)])
    copied.write_text(source.replace("owner_a", "owner_b"), encoding="utf-8")
    actual = le_cap_scan.scan_modules([(copied.name, copied.read_text(encoding="utf-8"))])
    assert [(cap.key, cap.call) for cap in actual] == [(cap.key, cap.call) for cap in original]
    with pytest.raises(AssertionError, match="changed source witness"):
        witness.assert_source_witnesses(
            witness.cap_witnesses(actual), witness.cap_witnesses(original)
        )


# (before, after) pairs that keep the scanner key and change only the source of an owner that the
# reviewed call reads. Each form is a distinct way Python binds a name or an attribute.
CAP_OWNER_FORMS = {
    "parameter-default": (
        "def f(n=64):\n    return call(max_bytes=n)\n",
        "def f(n=128):\n    return call(max_bytes=n)\n",
    ),
    "parameter-annotation": (
        "def f(n: int):\n    return call(max_bytes=n)\n",
        "def f(n: str):\n    return call(max_bytes=n)\n",
    ),
    "lambda-default": (
        "f = lambda n=1: call(max_bytes=n)\n",
        "f = lambda n=2: call(max_bytes=n)\n",
    ),
    "for-target": (
        "for n in (1, 2):\n    call(max_bytes=n)\n",
        "for n in (1, 2000):\n    call(max_bytes=n)\n",
    ),
    "async-for-target": (
        "async def f(src):\n    async for n in src_a:\n        call(max_bytes=n)\n",
        "async def f(src):\n    async for n in src_b:\n        call(max_bytes=n)\n",
    ),
    "comprehension-target": (
        "data = [call(max_bytes=n) for n in (1, 2)]\n",
        "data = [call(max_bytes=n) for n in (1, 2000)]\n",
    ),
    "with-target": (
        "with opener_a() as r:\n    r.read(max_bytes=5)\n",
        "with opener_b() as r:\n    r.read(max_bytes=5)\n",
    ),
    "except-name": (
        "try:\n    pass\nexcept OSError as exc:\n    call(max_bytes=exc.n)\n",
        "try:\n    pass\nexcept ValueError as exc:\n    call(max_bytes=exc.n)\n",
    ),
    "self-attribute": (
        "class R:\n    def __init__(self):\n        self.r = A()\n"
        "    def go(self):\n        self.r.read(max_bytes=5)\n",
        "class R:\n    def __init__(self):\n        self.r = B()\n"
        "    def go(self):\n        self.r.read(max_bytes=5)\n",
    ),
    "attribute-of-another-name": (
        "holder.r = A()\nholder.r.read(max_bytes=5)\n",
        "holder.r = B()\nholder.r.read(max_bytes=5)\n",
    ),
    "class-member": (
        "class C:\n    LIMIT = 5\n    def go(self):\n        call(max_bytes=self.LIMIT)\n",
        "class C:\n    LIMIT = 500\n    def go(self):\n        call(max_bytes=self.LIMIT)\n",
    ),
    "method-body": (
        "class C:\n    def read(self, **kw):\n        return 1\n"
        "    def go(self):\n        self.read(max_bytes=5)\n",
        "class C:\n    def read(self, **kw):\n        return 2\n"
        "    def go(self):\n        self.read(max_bytes=5)\n",
    ),
    "local-function-body": (
        "def read(**kw):\n    return 1\n\n\ndata = read(max_bytes=5)\n",
        "def read(**kw):\n    return 2\n\n\ndata = read(max_bytes=5)\n",
    ),
    "decorator-owner": (
        "@wrap_a\ndef read(**kw):\n    return 1\n\n\ndata = read(max_bytes=5)\n",
        "@wrap_b\ndef read(**kw):\n    return 1\n\n\ndata = read(max_bytes=5)\n",
    ),
    "class-base": (
        "class R(A):\n    pass\n\n\ndata = R().read(max_bytes=5)\n",
        "class R(B):\n    pass\n\n\ndata = R().read(max_bytes=5)\n",
    ),
    "subscript-store": (
        "table = {}\ntable['k'] = 5\ncall(max_bytes=table['k'])\n",
        "table = {}\ntable['k'] = 500\ncall(max_bytes=table['k'])\n",
    ),
    "match-capture": (
        "match x:\n    case [n, *_]:\n        call(max_bytes=n)\n",
        "match x:\n    case [*_, n]:\n        call(max_bytes=n)\n",
    ),
    "walrus-target": (
        "if (n := 5):\n    call(max_bytes=n)\n",
        "if (n := 500):\n    call(max_bytes=n)\n",
    ),
    "type-parameter": (
        "def f[T: int](n: T):\n    return call(max_bytes=T)\n",
        "def f[T: str](n: T):\n    return call(max_bytes=T)\n",
    ),
}


@pytest.mark.parametrize("form", sorted(CAP_OWNER_FORMS))
def test_cap_witness_binds_every_owner_form_under_the_same_key(form: str) -> None:
    # Names the snippets read but do not define: imported, so that only the form under test varies.
    prelude = "from stubs import A, B, call, holder, x, opener_a, opener_b, src_a, src_b\n"
    prelude += "from stubs import wrap_a, wrap_b\n"
    before, after = (prelude + text for text in CAP_OWNER_FORMS[form])
    original = le_cap_scan.scan_modules([("snippet.py", before)])
    actual = le_cap_scan.scan_modules([("snippet.py", after)])
    assert original and [cap.key for cap in actual] == [cap.key for cap in original]
    assert not any(cap.unbound for cap in (*original, *actual))
    with pytest.raises(AssertionError, match="changed source witness"):
        witness.assert_source_witnesses(
            witness.cap_witnesses(actual), witness.cap_witnesses(original)
        )
    witness.assert_source_witnesses(
        witness.cap_witnesses(original), witness.cap_witnesses(original)
    )


# The same forms for a table statement: the statement text and the entry count stay equal and only
# the owner of a name it reads changes.
TABLE_OWNER_FORMS = {
    "import-owner": (
        "from owner_a import EXTRA\nLABELS = ('left', EXTRA)\n",
        "from owner_b import EXTRA\nLABELS = ('left', EXTRA)\n",
    ),
    "module-assignment": (
        "EXTRA = ('x',)\nLABELS = ('left', *EXTRA)\n",
        "EXTRA = ('y',)\nLABELS = ('left', *EXTRA)\n",
    ),
    "parameter-default": (
        "def build(src='abc'):\n    table = str.maketrans(src, 'xyz')\n    return table\n",
        "def build(src='abd'):\n    table = str.maketrans(src, 'xyz')\n    return table\n",
    ),
    "for-target": (
        "for EXTRA in ('ab', 'cd'):\n    LABELS = ('left', EXTRA)\n",
        "for EXTRA in ('ab', 'ce'):\n    LABELS = ('left', EXTRA)\n",
    ),
    "with-target": (
        "with opener_a() as handle:\n    LABELS = ('left', handle.words)\n",
        "with opener_b() as handle:\n    LABELS = ('left', handle.words)\n",
    ),
    "attribute-store": (
        "settings.words = ('x',)\nLABELS = ('left', *settings.words)\n",
        "settings.words = ('y',)\nLABELS = ('left', *settings.words)\n",
    ),
    "class-member": (
        "class Base:\n    WORDS = ('x',)\n\n\nLABELS = ('left', *Base.WORDS)\n",
        "class Base:\n    WORDS = ('y',)\n\n\nLABELS = ('left', *Base.WORDS)\n",
    ),
    "local-function-body": (
        "def words():\n    return ('x',)\n\n\nLABELS = ('left', *words())\n",
        "def words():\n    return ('y',)\n\n\nLABELS = ('left', *words())\n",
    ),
    "comprehension-target": (
        "LABELS = ['left'] + [w for w in SOURCE_A]\nSOURCE_A = ()\n",
        "LABELS = ['left'] + [w for w in SOURCE_B]\nSOURCE_A = ()\nSOURCE_B = ()\n",
    ),
}


@pytest.mark.parametrize("form", sorted(TABLE_OWNER_FORMS))
def test_table_witness_binds_every_owner_form_under_the_same_key(form: str) -> None:
    prelude = "from stubs import opener_a, opener_b, settings\n"
    before, after = (prelude + text for text in TABLE_OWNER_FORMS[form])
    original = language_table_scan.scan_occurrences(before, "snippet.py")
    actual = language_table_scan.scan_occurrences(after, "snippet.py")
    assert original
    assert [hit.table for hit in actual] == [hit.table for hit in original]
    assert not any(hit.unbound for hit in (*original, *actual))
    with pytest.raises(AssertionError, match="changed source witness"):
        witness.assert_source_witnesses(
            witness.table_witnesses(actual), witness.table_witnesses(original)
        )


@pytest.mark.parametrize(
    "source", ["data = call(max_bytes=MISSING)\n", "data = missing.read(max_bytes=5)\n"]
)
def test_cap_witness_refuses_a_name_no_binding_form_defines(source: str) -> None:
    caps = le_cap_scan.scan_modules([("snippet.py", source)])
    assert caps[0].unbound
    with pytest.raises(witness.UnboundOwnerError, match="unbound owner"):
        witness.cap_witnesses(caps)


# Scope resolution (4A fix round 2). Each case reads ``LIMIT`` or ``n`` at one site whose live
# binding Python decides by scope, not by the name appearing somewhere in the module.
def _cases(cases: dict[str, Any]) -> list[Any]:
    """Named parameter sets. They are built in the decorator so that the scanned test tree sees
    no new module-level table: this module is itself part of the frozen C25 source census."""
    return [pytest.param(*(v if isinstance(v, tuple) else (v,)), id=k) for k, v in cases.items()]


_PRELUDE = "from stubs import call, flag\n"


@pytest.mark.parametrize(
    "source",
    _cases(
        {
            "star-import-defines-the-name": "from owner import *\ndata = call(max_bytes=LIMIT)\n",
            "star-import-may-shadow-an-explicit-binding": (
                "from owner import *\nLIMIT = 5\ndata = call(max_bytes=LIMIT)\n"
            ),
            "star-import-may-shadow-a-builtin": "from owner import *\ndata = call(max_bytes=max)\n",
            "unrelated-function-assignment": (
                "def unrelated():\n    LIMIT = 5\n    return LIMIT\n\n\n"
                "data = call(max_bytes=LIMIT)\n"
            ),
            "sibling-function-local": (
                "def first():\n    n = 1\n    return n\n\n\n"
                "def second():\n    return call(max_bytes=n)\n"
            ),
            "sibling-parameter": "def first(n=1):\n    return n\n\n\ndata = call(max_bytes=n)\n",
            "nonlocal-without-enclosing-binding": (
                "def outer():\n    def inner():\n        nonlocal n\n"
                "        return call(max_bytes=n)\n"
            ),
            "nonlocal-never-reaches-the-module": (
                "n = 1\n\n\ndef outer():\n    def inner():\n        nonlocal n\n"
                "        return call(max_bytes=n)\n"
            ),
            "deleted-at-module-level": "LIMIT = 5\ndel LIMIT\ndata = call(max_bytes=LIMIT)\n",
            "conditionally-deleted": (
                "LIMIT = 5\nif flag:\n    del LIMIT\ndata = call(max_bytes=LIMIT)\n"
            ),
            "deleted-in-the-function": (
                "def f():\n    n = 1\n    del n\n    return call(max_bytes=n)\n"
            ),
            "deleted-through-a-global-declaration": (
                "LIMIT = 5\n\n\ndef drop():\n    global LIMIT\n    del LIMIT\n\n\n"
                "data = call(max_bytes=LIMIT)\n"
            ),
            "deleted-and-never-bound": "def f():\n    del n\n    return call(max_bytes=n)\n",
            "class-body-name-in-a-method": (
                "class C:\n    LIMIT = 5\n\n    def go(self):\n"
                "        return call(max_bytes=LIMIT)\n"
            ),
            "class-body-name-in-a-comprehension": (
                "class C:\n    LIMIT = 5\n    data = [call(max_bytes=LIMIT) for _ in (1,)]\n"
            ),
            "comprehension-target-outside": (
                "values = [x for x in (1, 2)]\ndata = call(max_bytes=x)\n"
            ),
            "lambda-parameter-outside": "f = lambda n: n\ndata = call(max_bytes=n)\n",
            "except-name-after-the-handler": (
                "try:\n    pass\nexcept OSError as exc:\n    pass\ndata = call(max_bytes=exc)\n"
            ),
            "except-name-in-a-nested-scope": (
                "def f():\n    try:\n        pass\n    except OSError as exc:\n"
                "        return lambda: call(max_bytes=exc)\n"
            ),
        }
    ),
)
def test_cap_witness_refuses_when_the_live_binding_cannot_be_fixed(source: str) -> None:
    caps = le_cap_scan.scan_modules([("snippet.py", _PRELUDE + source)])
    assert len(caps) == 1
    assert caps[0].unbound, caps[0].binding_evidence
    with pytest.raises(witness.UnboundOwnerError, match="unbound owner"):
        witness.cap_witnesses(caps)


# Cases are (source, statements the evidence must contain, statements it must not contain).
@pytest.mark.parametrize(
    ("source", "included", "excluded"),
    _cases(
        {
            "global-declaration-binds-the-module-name": (
                "def setup():\n    global LIMIT\n    LIMIT = 5\n\n\ndata = call(max_bytes=LIMIT)\n",
                ["LIMIT = 5"],
                [],
            ),
            "global-skips-the-enclosing-function": (
                "n = 1\n\n\ndef f():\n    n = 2\n\n    def g():\n        global n\n"
                "        return call(max_bytes=n)\n",
                ["n = 1"],
                ["n = 2"],
            ),
            "nonlocal-skips-the-module": (
                "n = 1\n\n\ndef f():\n    n = 2\n\n    def g():\n        nonlocal n\n"
                "        return call(max_bytes=n)\n",
                ["n = 2"],
                ["n = 1"],
            ),
            "closure-binds-the-enclosing-function": (
                "n = 1\n\n\ndef f():\n    n = 2\n\n    def g():\n"
                "        return call(max_bytes=n)\n",
                ["n = 2"],
                ["n = 1"],
            ),
            "nonlocal-assignment-binds-the-enclosing-function": (
                "def f():\n    n = 2\n\n    def g():\n        nonlocal n\n        n = 3\n"
                "        return call(max_bytes=n)\n",
                ["n = 2", "n = 3"],
                [],
            ),
            "unrelated-function-assignment-is-not-evidence": (
                "LIMIT = 5\n\n\ndef unrelated():\n    LIMIT = 9\n    return LIMIT\n\n\n"
                "data = call(max_bytes=LIMIT)\n",
                ["LIMIT = 5"],
                ["LIMIT = 9"],
            ),
            "local-shadows-the-module-name": (
                "LIMIT = 5\n\n\ndef f():\n    LIMIT = 9\n    return call(max_bytes=LIMIT)\n",
                ["LIMIT = 9"],
                ["LIMIT = 5"],
            ),
            "comprehension-target-shadows-the-module-name": (
                "LIMIT = 5\ndata = [call(max_bytes=LIMIT) for LIMIT in (1, 2)]\n",
                ["for LIMIT in (1, 2)"],
                ["LIMIT = 5"],
            ),
            "class-body-name-in-the-class-body": (
                "class C:\n    LIMIT = 5\n    data = call(max_bytes=LIMIT)\n",
                ["LIMIT = 5"],
                [],
            ),
            "class-body-name-falls-back-to-the-module": (
                "LIMIT = 7\n\n\nclass C:\n    LIMIT = 5\n    data = call(max_bytes=LIMIT)\n",
                ["LIMIT = 5", "LIMIT = 7"],
                [],
            ),
            "class-body-name-is-skipped-for-the-module-name": (
                "LIMIT = 7\n\n\nclass C:\n    LIMIT = 5\n\n    def go(self):\n"
                "        return call(max_bytes=LIMIT)\n",
                ["LIMIT = 7"],
                ["LIMIT = 5"],
            ),
            "except-name-inside-the-handler": (
                "try:\n    pass\nexcept OSError as exc:\n    data = call(max_bytes=exc.n)\n",
                ["except OSError as exc"],
                [],
            ),
            "subscript-store-mutates-the-resolved-name": (
                "table = {}\n\n\ndef fill():\n    table['k'] = 5\n\n\n"
                "data = call(max_bytes=table['k'])\n",
                ["table = {}", "table['k'] = 5"],
                [],
            ),
            "subscript-store-of-another-scope-is-not-evidence": (
                "table = {}\n\n\ndef fill():\n    table = {}\n    table['k'] = 9\n\n\n"
                "data = call(max_bytes=table['k'])\n",
                ["table = {}"],
                ["table['k'] = 9"],
            ),
            "type-parameter-read-in-the-body": (
                "def f[T: int](n: T):\n    return call(max_bytes=T)\n",
                ["T: int"],
                [],
            ),
        }
    ),
)
def test_cap_witness_evidence_follows_python_scoping(
    source: str, included: list[str], excluded: list[str]
) -> None:
    caps = le_cap_scan.scan_modules([("snippet.py", _PRELUDE + source)])
    assert len(caps) == 1 and not caps[0].unbound
    joined = "\n".join(caps[0].binding_evidence)
    for statement in included:
        assert statement in joined, (statement, caps[0].binding_evidence)
    for statement in excluded:
        assert statement not in joined, (statement, caps[0].binding_evidence)
    witness.cap_witnesses(caps)


def _scope_forms() -> dict[str, tuple[str, str, str]]:
    """Form name -> (module body, letters whose ``N = ...`` must be evidence, letters it must not).

    Letters: M module, C class, F enclosing function, D inner class. A form is a place where one
    ``call(max_bytes=N)`` reads ``N``; ``test_scope_form_matches_live_python`` executes it, so a
    declared expectation that disagrees with CPython fails there. Built in a function, not a
    module-level table, because this module is itself part of the frozen C25 source census.
    """
    visible = {
        # Annotation scopes immediately within a class read its names (Python 3.12 reference,
        # Execution model, "Annotation scopes"); an eager read may still fall back to the module.
        "alias-value": (
            "class C:\n    N = @C@\n    type B = call(max_bytes=N)\n\n\nC.B.__value__\n",
            "CM",
            "",
        ),
        "generic-alias-value": (
            "class C:\n    N = @C@\n    type B[T] = list[call(max_bytes=N)]\n\n\nC.B.__value__\n",
            "CM",
            "",
        ),
        "alias-in-a-generic-class": (
            "class C[T]:\n    N = @C@\n    type B = call(max_bytes=N)\n\n\nC.B.__value__\n",
            "CM",
            "",
        ),
        "def-type-parameter-bound": (
            "class C:\n    N = @C@\n\n    def f[T: call(max_bytes=N)](self) -> None:\n"
            "        pass\n\n\nC.f.__type_params__[0].__bound__\n",
            "CM",
            "",
        ),
        "def-parameter-annotation": (
            "class C:\n    N = @C@\n\n    def f[T](self, x: call(max_bytes=N)) -> None:\n"
            "        pass\n",
            "CM",
            "",
        ),
        "def-return-annotation": (
            "class C:\n    N = @C@\n\n    def f[T](self) -> call(max_bytes=N):\n        pass\n",
            "CM",
            "",
        ),
        "class-bases": (
            "class C:\n    N = @C@\n\n    class D[T](list[call(max_bytes=N)]):\n        pass\n",
            "CM",
            "",
        ),
        "class-type-parameter-bound": (
            "class C:\n    N = @C@\n\n    class D[T: call(max_bytes=N)]:\n        pass\n\n\n"
            "C.D.__type_params__[0].__bound__\n",
            "CM",
            "",
        ),
        "annotation-read-before-the-class-binding": (
            "class C:\n    def f[T](self, x: call(max_bytes=N)) -> None:\n        pass\n\n"
            "    N = @C@\n",
            "CM",
            "",
        ),
        "annotation-skips-the-enclosing-function": (
            "def outer():\n    N = @F@\n\n    class C:\n"
            "        def f[T](self, x: call(max_bytes=N)) -> None:\n            pass\n\n"
            "        N = @C@\n\n    return C\n\n\nouter()\n",
            "CM",
            "F",
        ),
        "alias-prefers-the-class-over-the-enclosing-function": (
            "def outer():\n    N = @F@\n\n    class C:\n        N = @C@\n"
            "        type B = call(max_bytes=N)\n\n    return C\n\n\nouter().B.__value__\n",
            "CM",
            "F",
        ),
        "alias-without-a-class-name-reads-the-enclosing-function": (
            "def outer():\n    N = @F@\n\n    class C:\n        type B = call(max_bytes=N)\n\n"
            "    return C\n\n\nouter().B.__value__\n",
            "F",
            "CM",
        ),
        "plain-class-annotation": (
            "class C:\n    N = @C@\n    x: call(max_bytes=N) = 0\n",
            "CM",
            "",
        ),
        "plain-def-annotation": (
            "class C:\n    N = @C@\n\n    def f(self, x: call(max_bytes=N)) -> None:\n"
            "        pass\n",
            "CM",
            "",
        ),
    }
    # Scopes that are not annotation scopes never read the class body.
    hidden = {
        "method-body": (
            "class C:\n    N = @C@\n\n    def m(self) -> int:\n        return call(max_bytes=N)\n"
            "\n\nC().m()\n",
            "M",
            "C",
        ),
        "generic-method-body": (
            "class C:\n    N = @C@\n\n    def m[T](self) -> int:\n"
            "        return call(max_bytes=N)\n\n\nC().m()\n",
            "M",
            "C",
        ),
        "lambda-in-the-class-body": (
            "class C:\n    N = @C@\n    g = staticmethod(lambda: call(max_bytes=N))\n\n\nC.g()\n",
            "M",
            "C",
        ),
        "comprehension-in-the-class-body": (
            "class C:\n    N = @C@\n    ys = [call(max_bytes=N) for _ in range(1)]\n",
            "M",
            "C",
        ),
        "nested-class-body": (
            "class C:\n    N = @C@\n\n    class D:\n        y = call(max_bytes=N)\n",
            "M",
            "C",
        ),
        "nested-generic-class-body": (
            "class C:\n    N = @C@\n\n    class D[T]:\n        y = call(max_bytes=N)\n",
            "M",
            "C",
        ),
        "nested-generic-class-body-falls-back-past-the-outer-class": (
            "class C:\n    N = @C@\n\n    class D[T]:\n        y = call(max_bytes=N)\n"
            "        N = @D@\n",
            "MD",
            "C",
        ),
        "alias-in-a-nested-class": (
            "class C:\n    N = @C@\n\n    class D:\n        type B = call(max_bytes=N)\n\n\n"
            "C.D.B.__value__\n",
            "M",
            "C",
        ),
        "alias-in-a-method": (
            "class C:\n    N = @C@\n\n    def m(self) -> int:\n"
            "        type B = call(max_bytes=N)\n        return B.__value__\n\n\nC().m()\n",
            "M",
            "C",
        ),
    }
    return {**visible, **hidden}


def _live_values(source: str) -> set[int]:
    """Run a form with a recording ``call`` and return every ``max_bytes`` value it read."""
    seen: set[int] = set()

    def call(**keywords: int) -> int:
        seen.add(keywords["max_bytes"])
        return keywords["max_bytes"]

    stubs = types.ModuleType("stubs")
    stubs.call = call  # type: ignore[attr-defined]
    previous = sys.modules.get("stubs")
    sys.modules["stubs"] = stubs
    try:
        exec(compile(source, "<form>", "exec"), {"__name__": "form"})
    finally:
        if previous is None:
            del sys.modules["stubs"]
        else:
            sys.modules["stubs"] = previous
    return seen


def _check_scope_form(name: str, values: dict[str, int]) -> None:
    body, included, excluded = _scope_forms()[name]
    source = "from stubs import call\nN = @M@\n" + body
    for letter, value in values.items():
        source = source.replace(f"@{letter}@", str(value))
    live = _live_values(source)
    caps = le_cap_scan.scan_modules([("form.py", source)])
    assert len(caps) == 1 and not caps[0].unbound, caps[0].binding_evidence
    evidence = set(caps[0].binding_evidence)
    for letter, value in values.items():
        statement = f"N = {value}"
        if letter in included:
            assert statement in evidence, (letter, evidence)
        if letter in excluded:
            assert statement not in evidence, (letter, evidence)
            assert value not in live, (letter, live)  # the declared form must match CPython
        if value in live:
            assert statement in evidence, (letter, live, evidence)
    witness.cap_witnesses(caps)


@pytest.mark.parametrize("name", list(_scope_forms()))
def test_scope_form_matches_live_python(name: str) -> None:
    _check_scope_form(name, {"M": 11, "C": 555, "F": 7777, "D": 99999})


@settings(max_examples=12)
@given(
    module=st.integers(min_value=10, max_value=99),
    class_=st.integers(min_value=100, max_value=999),
    function=st.integers(min_value=1000, max_value=9999),
    inner=st.integers(min_value=10000, max_value=99999),
)
def test_scope_forms_evidence_covers_every_live_binding(
    module: int, class_: int, function: int, inner: int
) -> None:
    for name in _scope_forms():
        _check_scope_form(name, {"M": module, "C": class_, "F": function, "D": inner})


def test_a_changed_class_name_stales_a_type_alias_in_the_class_body() -> None:
    template = (
        "from stubs import call\nN = 1\n\n\nclass C:\n    N = {}\n    type B = call(max_bytes=N)\n"
    )
    before, after = (
        witness.cap_witnesses(le_cap_scan.scan_modules([("s.py", template.format(n))]))
        for n in (5, 9)
    )
    with pytest.raises(AssertionError, match="changed source witness"):
        witness.assert_source_witnesses(after, before)


_FUTURE = "from __future__ import annotations\n\nfrom stubs import call\n\nN = 1\n\n\n"


@pytest.mark.parametrize(
    "source",
    _cases(
        {
            "method-parameter": (
                _FUTURE + "class C:\n    N = 5\n\n    def f(self, x: call(max_bytes=N)) -> None:\n"
                "        pass\n"
            ),
            "method-return": (
                _FUTURE + "class C:\n    N = 5\n\n    def f(self) -> call(max_bytes=N):\n"
                "        pass\n"
            ),
            "generic-method-parameter": (
                _FUTURE + "class C:\n    N = 5\n\n"
                "    def f[T](self, x: call(max_bytes=N)) -> None:\n        pass\n"
            ),
            "class-annotation": _FUTURE + "class C:\n    N = 5\n    x: call(max_bytes=N) = 0\n",
        }
    ),
)
def test_a_deferred_annotation_reading_a_class_name_is_refused(source: str) -> None:
    caps = le_cap_scan.scan_modules([("snippet.py", source)])
    assert len(caps) == 1
    assert caps[0].unbound == ("N",), caps[0].binding_evidence
    with pytest.raises(witness.UnboundOwnerError, match="unbound owner"):
        witness.cap_witnesses(caps)


def test_a_deferred_annotation_reading_a_module_name_is_resolved() -> None:
    source = _FUTURE + "class C:\n    def f(self, x: call(max_bytes=N)) -> None:\n        pass\n"
    caps = le_cap_scan.scan_modules([("snippet.py", source)])
    assert len(caps) == 1 and not caps[0].unbound
    assert "N = 1" in caps[0].binding_evidence
    witness.cap_witnesses(caps)


def test_an_unrelated_same_name_edit_does_not_stale_the_witness() -> None:
    template = "LIMIT = 5\n\n\ndef unrelated():\n    LIMIT = {}\n\n\ndata = call(max_bytes=LIMIT)\n"
    before, after = (
        witness.cap_witnesses(le_cap_scan.scan_modules([("s.py", _PRELUDE + template.format(n))]))
        for n in (9, 10)
    )
    witness.assert_source_witnesses(after, before)


@pytest.mark.parametrize(
    "source",
    _cases(
        {
            "star-import": "from owner import *\nLABELS = ('left', *EXTRA)\n",
            "unrelated-function-assignment": (
                "def unrelated():\n    EXTRA = ('x',)\n    return EXTRA\n\n\n"
                "LABELS = ('left', *EXTRA)\n"
            ),
            "deleted": "EXTRA = ('x',)\ndel EXTRA\nLABELS = ('left', *EXTRA)\n",
            "class-body-name-in-a-function": (
                "class Base:\n    EXTRA = ('x',)\n\n\n"
                "def build():\n    return str.maketrans(EXTRA, 'xyz')\n"
            ),
        }
    ),
)
def test_table_witness_refuses_when_the_live_binding_cannot_be_fixed(source: str) -> None:
    hits = language_table_scan.scan_occurrences(source, "snippet.py")
    assert hits and any(hit.unbound for hit in hits)
    with pytest.raises(witness.UnboundOwnerError, match="unbound owner"):
        witness.table_witnesses(hits)


def _labels_hit(source: str) -> language_table_scan.TableOccurrence:
    (hit,) = (
        item
        for item in language_table_scan.scan_occurrences(source, "snippet.py")
        if item.table.name == "LABELS"
    )
    return hit


def test_table_witness_evidence_follows_python_scoping() -> None:
    source = (
        "EXTRA = ('x',)\n\n\ndef unrelated():\n    EXTRA = ('y',)\n    return EXTRA\n\n\n"
        "LABELS = ('left', *EXTRA)\n"
    )
    hit = _labels_hit(source)
    assert not hit.unbound
    assert "EXTRA = ('x',)" in hit.binding_evidence
    assert "EXTRA = ('y',)" not in hit.binding_evidence


def test_table_global_declaration_binds_the_module_name() -> None:
    source = "def setup():\n    global EXTRA\n    EXTRA = ('x',)\n\n\nLABELS = ('left', *EXTRA)\n"
    hit = _labels_hit(source)
    assert not hit.unbound and "EXTRA = ('x',)" in hit.binding_evidence


def test_table_witness_refuses_a_name_no_binding_form_defines() -> None:
    hits = language_table_scan.scan_occurrences("LABELS = ('left', *MISSING)\n", "snippet.py")
    assert hits[0].unbound == ("MISSING",)
    with pytest.raises(witness.UnboundOwnerError, match="unbound owner"):
        witness.table_witnesses(hits)


def test_builtins_and_module_globals_are_not_unbound_owners() -> None:
    caps = le_cap_scan.scan_modules(
        [("snippet.py", "data = len(max_bytes=len(__file__ + __name__))\n")]
    )
    assert caps and not caps[0].unbound


@pytest.mark.parametrize(
    ("source", "reduced"),
    [
        ("data = read(max_bytes=5)\ndata = read(max_bytes=5)\n", "data = read(max_bytes=5)\n"),
        ("data = read(max_bytes=5)\ndata = read(max_bytes=7)\n", "data = read(max_bytes=5)\n"),
    ],
)
def test_cap_witness_refuses_a_dropped_occurrence(source: str, reduced: str) -> None:
    caps = [*le_cap_scan.scan_modules([("snippet.py", "read = len\n" + source)])]
    kept = le_cap_scan.scan_modules([("snippet.py", "read = len\n" + reduced)])
    assert len(kept) < len(caps)
    with pytest.raises(AssertionError, match="stale source witness"):
        witness.assert_source_witnesses(witness.cap_witnesses(kept), witness.cap_witnesses(caps))


@pytest.mark.parametrize(
    ("source", "reduced"),
    [
        (
            "LABELS = ('left', 'right')\nLABELS = ('left', 'right')\n",
            "LABELS = ('left', 'right')\n",
        ),
        ("LABELS = ('left', 'right')\nOTHER = ('up', 'down')\n", "LABELS = ('left', 'right')\n"),
    ],
)
def test_table_witness_refuses_a_dropped_occurrence(source: str, reduced: str) -> None:
    original = language_table_scan.scan_occurrences(source, "snippet.py")
    kept = language_table_scan.scan_occurrences(reduced, "snippet.py")
    assert len(kept) < len(original)
    with pytest.raises(AssertionError, match="stale source witness"):
        witness.assert_source_witnesses(
            witness.table_witnesses(kept), witness.table_witnesses(original)
        )


def _synthetic_root(base: Path) -> Path:
    """A tiny repository root: one cap site, empty registries, an existing ``tasks`` directory."""
    root = base / "root"
    (root / "src" / "image_correction").mkdir(parents=True)
    (root / "src" / "image_correction" / "m.py").write_text(
        "from provider import read\ndata = read(max_bytes=5)\n", encoding="utf-8"
    )
    (root / "tests" / "fixtures").mkdir(parents=True)
    (root / "tests" / "fixtures" / "language_table_registry.json").write_text(
        '{"tables": [], "reasons": {}}', encoding="utf-8"
    )
    (root / "tests" / "support").mkdir()
    (root / "tests" / "support" / "le_cap_inventory.json").write_text(
        '{"rows": []}', encoding="utf-8"
    )
    (root / "tasks").mkdir()
    return root


def _link_directory(link: Path, target: Path) -> None:
    """Create a directory link without elevated rights: a junction on Windows, else a symlink."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_manifest_renderer_writes_inside_the_root_and_keeps_stdout(
    tmp_path: Path, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    root = _synthetic_root(tmp_path)
    witness.main([str(root)])
    printed = capsysbinary.readouterr().out
    assert printed.startswith(b'{\n  "schema": "ratchet-source-witnesses-v1"')
    witness.main([str(root), "--output", "tasks/relative.json"])
    witness.main([str(root), "--output", str(root / "tasks" / "absolute.json")])
    assert capsysbinary.readouterr().out == b""
    assert (root / "tasks" / "relative.json").read_bytes() == printed
    assert (root / "tasks" / "absolute.json").read_bytes() == printed


@pytest.mark.parametrize("form", ["dotdot", "absolute", "link"])
def test_manifest_renderer_refuses_an_output_outside_the_root(tmp_path: Path, form: str) -> None:
    root = _synthetic_root(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    if form == "dotdot":
        output = Path("..") / "outside" / "stolen.json"
    elif form == "absolute":
        output = outside / "stolen.json"
    else:
        _link_directory(root / "tasks" / "escape", outside)
        output = Path("tasks") / "escape" / "stolen.json"
    with pytest.raises(witness.WitnessError, match="resolves outside the root"):
        witness.main([str(root), "--output", str(output)])
    assert list(outside.iterdir()) == []


def test_manifest_renderer_does_not_write_through_a_hard_link(tmp_path: Path) -> None:
    """An in-root hard link to a file outside the root must keep its old content."""
    root = _synthetic_root(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.json"
    victim.write_text("outside content", encoding="utf-8")
    try:
        os.link(victim, root / "tasks" / "linked.json")
    except OSError as error:
        pytest.skip(f"hard links are unavailable here: {error}")
    witness.main([str(root), "--output", "tasks/linked.json"])
    assert victim.read_text(encoding="utf-8") == "outside content"
    assert (root / "tasks" / "linked.json").read_bytes().startswith(b'{\n  "schema"')
    assert [item.name for item in (root / "tasks").iterdir()] == ["linked.json"]


def test_manifest_renderer_leaves_no_temporary_file_when_the_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _synthetic_root(tmp_path)

    def refuse(source: object, target: object) -> None:
        raise OSError("replace refused")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError, match="replace refused"):
        witness.main([str(root), "--output", "tasks/out.json"])
    assert list((root / "tasks").iterdir()) == []


def _read_only(path: Path) -> None:
    path.chmod(stat.S_IREAD)


def test_manifest_renderer_leaves_no_temporary_file_when_the_target_is_read_only(
    tmp_path: Path,
) -> None:
    """Windows refuses to replace a read-only target; the copied mode must not strand the temp."""
    root = _synthetic_root(tmp_path)
    target = root / "tasks" / "locked.json"
    target.write_text("old content", encoding="utf-8")
    _read_only(target)
    try:
        try:
            witness.main([str(root), "--output", "tasks/locked.json"])
            replaced = True
        except PermissionError:
            replaced = False
        assert [item.name for item in (root / "tasks").iterdir()] == ["locked.json"]
        assert target.read_bytes().startswith(b'{\n  "schema"') == replaced
    finally:
        target.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_manifest_renderer_removes_a_read_only_temporary_file_after_a_refused_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _synthetic_root(tmp_path)
    target = root / "tasks" / "locked.json"
    target.write_text("old content", encoding="utf-8")
    _read_only(target)

    def refuse(source: object, destination: object) -> None:
        raise PermissionError("replace refused")

    monkeypatch.setattr(os, "replace", refuse)
    try:
        with pytest.raises(PermissionError, match="replace refused"):
            witness.main([str(root), "--output", "tasks/locked.json"])
        assert [item.name for item in (root / "tasks").iterdir()] == ["locked.json"]
        assert target.read_text(encoding="utf-8") == "old content"
    finally:
        target.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_witness_module_gates_are_not_bare_assert_statements() -> None:
    """``python -O`` strips ``assert``; a gate in the support module must be an explicit raise."""
    path = Path(witness.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assert [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Assert)] == []


def test_missing_source_witness_does_not_admit_a_registered_key(tmp_path: Path) -> None:
    source = "from provider import read\ndata = read(max_bytes=12)\n"
    caps = le_cap_scan.scan_modules([("snippet.py", source)])
    cap = caps[0]
    registry_row = {"class": "protocol-bound", "reason": "Synthetic fixture wire extent"}
    for field in ("key", "file", "scope", "field", "value", "bounds"):
        registry_row[field] = getattr(cap, field)
    document = witness.build_manifest(
        caps, [], {"rows": [registry_row]}, {"tables": [], "reasons": {}}
    )
    assert document["slices"][0]["rows"][0][-2] == "unchanged"
    document["slices"][0]["rows"] = []
    copy = tmp_path / "manifest.json"
    copy.write_text(witness.render_manifest(document), encoding="utf-8", newline="\n")
    frozen = witness.manifest_witnesses(json.loads(copy.read_text(encoding="utf-8")), "C13")
    with pytest.raises(AssertionError, match="missing source witness"):
        witness.assert_source_witnesses(witness.cap_witnesses(caps), frozen)


@given(shift=st.integers(min_value=1, max_value=200))
def test_witnesses_ignore_line_shifts_and_comments(shift: int) -> None:
    source = "from provider import read\nLABELS = ['left', 'right']\ndata = read(max_bytes=12)\n"
    shifted = "\n" * shift + "# stable content\n" + source.replace("['left'", "[ 'left'")
    original_cap = witness.cap_witnesses(le_cap_scan.scan_modules([("snippet.py", source)]))
    shifted_cap = witness.cap_witnesses(le_cap_scan.scan_modules([("snippet.py", shifted)]))
    original_table = witness.table_witnesses(
        language_table_scan.scan_occurrences(source, "snippet.py")
    )
    shifted_table = witness.table_witnesses(
        language_table_scan.scan_occurrences(shifted, "snippet.py")
    )
    assert shifted_cap[0].line != original_cap[0].line
    assert shifted_table[0].line != original_table[0].line
    witness.assert_source_witnesses(shifted_cap, original_cap)
    witness.assert_source_witnesses(shifted_table, original_table)
