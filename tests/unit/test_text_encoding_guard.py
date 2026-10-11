"""Text files are read and written with an explicit encoding on every platform.

The GitHub Windows runner decodes bare text opens as cp1252, so one committed config with a
curly quote made ``Path.read_text()`` raise ``UnicodeDecodeError`` there while the UTF-8
developer machines passed. Binary access and calls that name an encoding are exempt.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNED = ("src", "scripts", "tests", "tools")
# ``read_text()`` takes no positional text-mode argument that selects an encoding; the
# positional index of ``encoding`` in ``write_text(data, encoding=...)`` is 1.
ENCODING_POSITION = {"read_text": 0, "write_text": 1}


def bare_text_calls(source: str) -> list[tuple[int, str]]:
    """Line and method of every ``read_text``/``write_text`` call that omits the encoding."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        position = ENCODING_POSITION.get(node.func.attr)
        if position is None or len(node.args) > position:
            continue
        if any(keyword.arg in ("encoding", None) for keyword in node.keywords):
            continue
        found.append((node.lineno, node.func.attr))
    return found


def test_guard_detects_each_bare_spelling() -> None:
    source = (
        "a.read_text()\n"
        "a.write_text(data)\n"
        "a.read_text(errors='strict')\n"
        "a.read_text(encoding='utf-8')\n"
        "a.write_text(data, 'utf-8')\n"
        "a.write_text(data, **options)\n"
    )
    assert bare_text_calls(source) == [(1, "read_text"), (2, "write_text"), (3, "read_text")]


def test_no_bare_text_read_or_write_in_the_project() -> None:
    offenders = []
    for directory in SCANNED:
        for path in sorted((ROOT / directory).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            offenders += [
                f"{path.relative_to(ROOT).as_posix()}:{line} {method}()"
                for line, method in bare_text_calls(source)
            ]
    assert not offenders, "name encoding='utf-8' for: " + ", ".join(offenders[:20])
