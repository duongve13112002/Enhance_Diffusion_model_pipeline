"""spawn_flags.py (decision 756): CREATE_NO_WINDOW is ORed on Windows, absent elsewhere, never replaces a flag."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_codex import cw

sf = cw.sibling("spawn_flags")
NO_WINDOW = (
    0x08000000  # Win32 CREATE_NO_WINDOW, spelled out so a wrong constant in the module fails here
)
NEW_PROCESS_GROUP = 0x00000200
SUSPENDED = 0x00000004


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sf, "NATIVE_WINDOWS", True)


@pytest.fixture
def posix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sf, "NATIVE_WINDOWS", False)


def test_the_constants_are_the_win32_values() -> None:
    assert (sf.CREATE_NO_WINDOW, sf.CREATE_NEW_CONSOLE, sf.DETACHED_PROCESS) == (
        NO_WINDOW,
        0x10,
        0x8,
    )


@pytest.mark.parametrize("flags", [0, NEW_PROCESS_GROUP, SUSPENDED, NEW_PROCESS_GROUP | SUSPENDED])
@pytest.mark.usefixtures("windows")
def test_windows_ors_the_flag_into_the_existing_flags(flags: int) -> None:
    assert sf.windows_no_window(flags) == flags | NO_WINDOW
    assert sf.with_no_window({"creationflags": flags, "cwd": "x"}) == {
        "creationflags": flags | NO_WINDOW,
        "cwd": "x",
    }


@pytest.mark.usefixtures("windows")
def test_windows_default_is_the_bare_flag_and_the_call_is_idempotent() -> None:
    assert sf.with_no_window() == {"creationflags": NO_WINDOW}
    once = sf.windows_no_window(NEW_PROCESS_GROUP)
    assert sf.windows_no_window(once) == once


@pytest.mark.usefixtures("posix")
def test_off_windows_nothing_is_added_and_the_key_is_absent() -> None:
    assert sf.windows_no_window(0) == 0
    assert sf.windows_no_window(NEW_PROCESS_GROUP) == NEW_PROCESS_GROUP
    assert (
        sf.with_no_window() == {}
    )  # POSIX Popen rejects a non-zero creationflags, runners stay untouched
    assert sf.with_no_window({"cwd": "x"}) == {"cwd": "x"}


@pytest.mark.usefixtures("posix")
def test_the_windows_only_switch_overrides_the_probe() -> None:
    assert sf.windows_no_window(SUSPENDED, windows=True) == SUSPENDED | NO_WINDOW
    assert sf.windows_no_window(SUSPENDED, windows=False) == SUSPENDED


@pytest.mark.parametrize("flag", [0x10, 0x8, 0x10 | NEW_PROCESS_GROUP])
@pytest.mark.usefixtures("windows")
def test_a_request_for_its_own_console_is_refused(flag: int) -> None:
    with pytest.raises(ValueError, match="CREATE_NEW_CONSOLE"):
        sf.windows_no_window(flag)


@pytest.mark.parametrize("bad", [-1, True, 1.5, "4", None])
@pytest.mark.usefixtures("windows")
def test_a_malformed_flag_value_is_refused(bad: object) -> None:
    with pytest.raises(ValueError, match="non-negative integer"):
        sf.windows_no_window(bad)  # type: ignore[arg-type]


@given(st.integers(min_value=0, max_value=2**32 - 1))
def test_property_windows_keeps_every_bit_and_adds_exactly_one(flags: int) -> None:
    if flags & (0x10 | 0x8):
        with pytest.raises(ValueError):
            sf.windows_no_window(flags, windows=True)
    else:
        result = sf.windows_no_window(flags, windows=True)
        assert result & flags == flags and result ^ flags in (0, NO_WINDOW) and result & NO_WINDOW
        assert sf.windows_no_window(flags, windows=False) == flags  # off Windows: identity


def test_the_module_never_reads_the_windows_only_subprocess_constant() -> None:
    """subprocess.CREATE_NO_WINDOW does not exist on Linux: the helper holds its own value."""
    source = Path(sf.__file__).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        assert not (isinstance(node, ast.Attribute) and node.attr == "CREATE_NO_WINDOW")
        assert not (
            isinstance(node, ast.Import) and any(a.name == "subprocess" for a in node.names)
        )
