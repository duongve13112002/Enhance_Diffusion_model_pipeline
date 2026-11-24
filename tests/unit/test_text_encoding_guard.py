"""Text files are read and written with an explicit encoding on every platform.

The GitHub Windows runner decodes bare text opens as cp1252, so one committed config with a
curly quote made ``Path.read_text()`` raise ``UnicodeDecodeError`` there while the UTF-8
developer machines passed. Binary access and calls that name an encoding are exempt.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The scanned set is every tracked Python file (R3-T93 4E E4): a hand-listed directory scope
# missed 51 bare reads in ``tasks/``. Floor of the coverage guard; the repository holds ~1,950.
MIN_TRACKED_PYTHON_FILES = 1_000
# ``read_text()`` takes no positional text-mode argument that selects an encoding; the
# positional index of ``encoding`` in ``write_text(data, encoding=...)`` is 1.
ENCODING_POSITION = {"read_text": 0, "write_text": 1}


def tracked_python_files(root: Path = ROOT) -> list[Path]:
    """``git ls-files`` of ``*.py``; a git failure is an error, there is no glob fall back."""
    result = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"], cwd=root, capture_output=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"git ls-files failed: {result.stderr.decode(errors='replace')}")
    names = [name for name in result.stdout.decode("utf-8").split("\0") if name]
    return sorted(root / name for name in names if (root / name).is_file())


def _bare_builtin_open(node: ast.Call) -> bool:
    """Builtin ``open`` in text mode with no encoding (a non-literal mode is not judged).

    ``open(file, mode, buffering, encoding)``; a ``Path.open("a")`` cannot be told apart from
    ``ZipFile.open("a")`` syntactically, so attribute ``open`` calls are not scanned.
    """
    if any(keyword.arg in ("encoding", None) for keyword in node.keywords) or len(node.args) > 3:
        return False
    mode: ast.expr | None = node.args[1] if len(node.args) > 1 else None
    for keyword in node.keywords:
        if keyword.arg == "mode":
            mode = keyword.value
    if mode is None:
        return True
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" not in mode.value


def bare_text_calls(source: str) -> list[tuple[int, str]]:
    """Line and method of every ``read_text``/``write_text`` call that omits the encoding."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "open"
        ):
            if _bare_builtin_open(node):
                found.append((node.lineno, "open"))
            continue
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
        "open(path)\n"
        "open(path, 'w')\n"
        "open(path, mode='r')\n"
        "open(path, 'rb')\n"
        "open(path, encoding='utf-8')\n"
        "open(path, 'r', -1, 'utf-8')\n"
        "open(path, mode)\n"
        "archive.open('a')\n"
    )
    assert bare_text_calls(source) == [
        (1, "read_text"),
        (2, "write_text"),
        (3, "read_text"),
        (7, "open"),
        (8, "open"),
        (9, "open"),
    ]


def test_scan_set_covers_every_tracked_directory_that_holds_python() -> None:
    files = tracked_python_files()
    scanned = {path.relative_to(ROOT).parts[0] for path in files}

    assert len(files) >= MIN_TRACKED_PYTHON_FILES
    assert {"src", "scripts", "tests", "tools", "tasks"} <= scanned


def test_no_bare_text_read_or_write_in_the_project() -> None:
    offenders = []
    for path in tracked_python_files():
        source = path.read_text(encoding="utf-8")
        offenders += [
            f"{path.relative_to(ROOT).as_posix()}:{line} {method}()"
            for line, method in bare_text_calls(source)
        ]
    assert not offenders, "name encoding='utf-8' for: " + ", ".join(offenders[:20])
