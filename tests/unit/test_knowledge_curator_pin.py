"""Curator PIN vault: stored format, attempt budget, replacement rules and bounds."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import image_correction.knowledge_curator_pin as pin_module
from image_correction.knowledge_curator_pin import (
    PIN_FORMAT,
    CuratorPinError,
    PinVault,
    ScryptCost,
    StoredPin,
    SystemConsole,
    encode_pin_line,
    normalize_pin,
    parse_pin_line,
)
from image_correction.paths import ProjectPaths
from tests.knowledge_curator_support import (
    CHEAP_PIN_COST,
    TEST_PIN,
    ScriptedConsole,
    secrets_dir,
    store_test_pin,
)

CURATOR = "local-curator"
PIN_FILE = ".secrets/curator-pin"


def _vault(root: Path, **overrides: object) -> PinVault:
    options: dict[str, object] = {"max_attempts": 3, "min_length": 8, "cost": CHEAP_PIN_COST}
    options.update(overrides)
    return PinVault(ProjectPaths(root), PIN_FILE, **options)  # type: ignore[arg-type]


def _slots(root: Path) -> list[str]:
    return sorted(path.name for path in (root / ".secrets").glob("curator-pin.attempt-*"))


def _line(pin: str = TEST_PIN, curator: str = CURATOR) -> str:
    return encode_pin_line(curator, normalize_pin(pin, min_length=1), cost=CHEAP_PIN_COST)


# --- stored line ------------------------------------------------------------------------


def test_line_round_trips_and_never_contains_the_pin() -> None:
    line = _line()
    stored = parse_pin_line(line)
    assert stored.curator_id == CURATOR
    assert stored.cost == CHEAP_PIN_COST
    assert stored.matches(normalize_pin(TEST_PIN, min_length=1))
    assert not stored.matches(normalize_pin("correct horsf", min_length=1))
    assert TEST_PIN not in line
    assert line != _line(), "a fresh salt makes every stored line different"


def test_default_cost_is_the_documented_scrypt_constants() -> None:
    line = encode_pin_line(CURATOR, normalize_pin(TEST_PIN, min_length=1))
    stored = parse_pin_line(line)
    assert (stored.cost.n, stored.cost.r, stored.cost.p) == (2**17, 8, 1)
    assert stored.matches(normalize_pin(TEST_PIN, min_length=1))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda parts: parts[:-1],
        lambda parts: [*parts, "extra"],
        lambda parts: ["curator-pin-scrypt-v2", *parts[1:]],
        lambda parts: [*parts[:2], "8192", *parts[3:]],  # below the cost floor
        lambda parts: [*parts[:2], str(2**30), *parts[3:]],  # above the memory ceiling
        lambda parts: [*parts[:2], "20000", *parts[3:]],  # not a power of two
        lambda parts: [*parts[:3], "0", *parts[4:]],
        lambda parts: [*parts[:4], "99", *parts[5:]],
        lambda parts: [*parts[:2], "\uff11\uff16384", *parts[3:]],  # fullwidth digits
        lambda parts: [*parts[:5], "ab", parts[6]],
        lambda parts: [*parts[:6], parts[6].upper()],
        lambda parts: [parts[0], "Not A Valid Id", *parts[2:]],
    ],
)
def test_parse_refuses_anything_but_the_exact_format(mutate: object) -> None:
    parts = _line().split("$")
    with pytest.raises(CuratorPinError):
        parse_pin_line("$".join(mutate(parts)))  # type: ignore[operator]


def test_stored_format_name_is_pinned() -> None:
    assert _line().startswith(f"{PIN_FORMAT}$")


@pytest.mark.parametrize(
    "bad", ["", "short", "x" * 129, "tab\tinside!", "new\nline!!", "nul\x00byte!"]
)
def test_pin_text_bounds(bad: str) -> None:
    with pytest.raises(CuratorPinError):
        normalize_pin(bad, min_length=6)


def test_equivalent_unicode_forms_give_one_pin() -> None:
    fullwidth = "".join(chr(ord(char) + 0xFEE0) if char != " " else char for char in TEST_PIN)
    assert fullwidth != TEST_PIN
    assert normalize_pin(fullwidth, min_length=8) == normalize_pin(TEST_PIN, min_length=8)


@pytest.mark.parametrize("cost", [ScryptCost(2**13, 8, 1), ScryptCost(2**14, 0, 1)])
def test_encoding_refuses_costs_outside_the_bounds(cost: ScryptCost) -> None:
    with pytest.raises(CuratorPinError):
        encode_pin_line(CURATOR, b"abcdefgh", cost=cost)


# --- vault: creation and replacement ----------------------------------------------------


def test_set_pin_creates_an_owner_only_file_without_the_pin(project_tmp: Path) -> None:
    store_test_pin(project_tmp, CURATOR)
    target = project_tmp / PIN_FILE
    text = target.read_text(encoding="ascii")
    assert text.startswith(f"{PIN_FORMAT}${CURATOR}$")
    assert TEST_PIN not in text
    if os.name == "posix":
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
    _vault(project_tmp).verify(ScriptedConsole(TEST_PIN), curator_id=CURATOR, action="test")


def test_set_pin_needs_the_secrets_directory_and_matching_entries(project_tmp: Path) -> None:
    with pytest.raises(CuratorPinError, match=r"\.secrets/ directory does not exist"):
        _vault(project_tmp).set_pin(ScriptedConsole(TEST_PIN, TEST_PIN), curator_id=CURATOR)
    secrets_dir(project_tmp)
    with pytest.raises(CuratorPinError, match="differ"):
        _vault(project_tmp).set_pin(ScriptedConsole(TEST_PIN, "another one"), curator_id=CURATOR)
    with pytest.raises(CuratorPinError, match="PIN must be"):
        _vault(project_tmp).set_pin(ScriptedConsole("short", "short"), curator_id=CURATOR)
    assert not (project_tmp / PIN_FILE).exists()


def test_set_pin_refuses_to_replace_without_the_current_pin(project_tmp: Path) -> None:
    store_test_pin(project_tmp, CURATOR)
    target = project_tmp / PIN_FILE
    before = target.read_bytes()
    attacker = ScriptedConsole("guess number 1", "guess number 2", "guess number 3", "newpin-1234")
    with pytest.raises(CuratorPinError):
        _vault(project_tmp).set_pin(attacker, curator_id=CURATOR)
    assert target.read_bytes() == before
    assert "newpin-1234" in attacker.secrets, "the new PIN was never even requested"


def test_set_pin_replaces_after_the_current_pin(project_tmp: Path) -> None:
    store_test_pin(project_tmp, CURATOR)
    _vault(project_tmp).set_pin(
        ScriptedConsole(TEST_PIN, "brand new pin", "brand new pin"), curator_id=CURATOR
    )
    vault = _vault(project_tmp)
    vault.verify(ScriptedConsole("brand new pin"), curator_id=CURATOR, action="test")
    with pytest.raises(CuratorPinError):
        vault.verify(ScriptedConsole(TEST_PIN, TEST_PIN, TEST_PIN), curator_id=CURATOR, action="x")
    assert not list((project_tmp / ".secrets").glob("*.new"))


@pytest.mark.parametrize("replace", [False, True])
@pytest.mark.parametrize("error", [OSError("private"), ValueError("private")])
def test_a_refused_permission_write_removes_the_file_and_reports_the_fixed_error(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, replace: bool, error: Exception
) -> None:
    target = project_tmp / PIN_FILE
    if replace:
        store_test_pin(project_tmp, CURATOR)
        before = target.read_bytes()
        console = ScriptedConsole(TEST_PIN, "brand new pin", "brand new pin")
    else:
        secrets_dir(project_tmp)
        console = ScriptedConsole(TEST_PIN, TEST_PIN)

    def refuse(_path: Path) -> None:
        raise error

    monkeypatch.setattr(pin_module, "_restrict_permissions", refuse)
    with pytest.raises(CuratorPinError, match="permissions are too broad") as raised:
        _vault(project_tmp).set_pin(console, curator_id=CURATOR)
    assert "private" not in str(raised.value) and raised.value.__cause__ is None
    assert not list((project_tmp / ".secrets").glob("*.new"))
    if replace:
        assert target.read_bytes() == before
    else:
        assert not target.exists()


@pytest.mark.skipif(os.name != "nt", reason="real Windows DACL")
def test_the_stored_pin_file_carries_exactly_one_protected_current_user_ace(
    project_tmp: Path,
) -> None:
    from image_correction.secrets import SecretLoader

    store_test_pin(project_tmp, CURATOR)
    sddl, sid, token = SecretLoader._read_windows_security(project_tmp / PIN_FILE)
    assert SecretLoader._windows_sddl_is_restricted(sddl, sid, token)
    dacl = sddl.partition("D:")[2]
    assert dacl in {f"{flags}(A;;FA;;;{who})" for flags in ("P", "PAI") for who in (sid, token)}


@pytest.mark.parametrize(
    "location",
    [".secrets/sub/pin", "secrets/pin", "pin", ".secrets/../pin", "/abs/.secrets/pin", ".secrets/"],
)
def test_pin_file_must_be_a_direct_secrets_child(project_tmp: Path, location: str) -> None:
    with pytest.raises(CuratorPinError):
        PinVault(ProjectPaths(project_tmp), location, max_attempts=3, min_length=8)


# --- vault: verification and the attempt budget -----------------------------------------


def test_verify_without_a_pin_file_is_a_setup_error_and_asks_nothing(project_tmp: Path) -> None:
    secrets_dir(project_tmp)
    console = ScriptedConsole(TEST_PIN)
    with pytest.raises(CuratorPinError, match="run set-pin"):
        _vault(project_tmp).verify(console, curator_id=CURATOR, action="x")
    assert console.prompts == []


def test_verify_refuses_a_pin_stored_for_another_curator(project_tmp: Path) -> None:
    store_test_pin(project_tmp, "other-curator")
    console = ScriptedConsole(TEST_PIN)
    with pytest.raises(CuratorPinError, match="different curator"):
        _vault(project_tmp).verify(console, curator_id=CURATOR, action="x")
    assert console.prompts == []


def test_wrong_pins_lock_the_vault_and_a_correct_one_is_then_refused(project_tmp: Path) -> None:
    store_test_pin(project_tmp, CURATOR)
    vault = _vault(project_tmp)
    console = ScriptedConsole("wrong pin one", "wrong pin two", "wrong pin 333", TEST_PIN)
    with pytest.raises(CuratorPinError, match="no attempts are left"):
        vault.verify(console, curator_id=CURATOR, action="x")
    assert len(console.prompts) == 3
    assert _slots(project_tmp) == [
        "curator-pin.attempt-0",
        "curator-pin.attempt-1",
        "curator-pin.attempt-2",
    ]
    again = ScriptedConsole(TEST_PIN)
    with pytest.raises(CuratorPinError, match="locked"):
        vault.verify(again, curator_id=CURATOR, action="x")
    assert again.prompts == [], "a locked vault never asks for the PIN"
    for slot in _slots(project_tmp):  # the documented manual unlock
        (project_tmp / ".secrets" / slot).unlink()
    vault.verify(ScriptedConsole(TEST_PIN), curator_id=CURATOR, action="x")


def test_failures_persist_across_runs_and_success_clears_them(project_tmp: Path) -> None:
    store_test_pin(project_tmp, CURATOR)
    for _ in range(2):  # two separate runs: one wrong PIN, then the prompt dies (also a failure)
        with pytest.raises(CuratorPinError):
            _vault(project_tmp, max_attempts=5).verify(
                ScriptedConsole("wrong pin one"), curator_id=CURATOR, action="x"
            )
    assert len(_slots(project_tmp)) == 4
    _vault(project_tmp, max_attempts=5).verify(
        ScriptedConsole(TEST_PIN), curator_id=CURATOR, action="x"
    )
    assert _slots(project_tmp) == []


def test_a_crash_while_prompting_still_spends_an_attempt(project_tmp: Path) -> None:
    store_test_pin(project_tmp, CURATOR)
    with pytest.raises(CuratorPinError):
        _vault(project_tmp).verify(ScriptedConsole(), curator_id=CURATOR, action="x")
    assert len(_slots(project_tmp)) == 1


@pytest.mark.parametrize("limit", [1, 2, 5])
def test_attempt_limit_is_a_setting(project_tmp: Path, limit: int) -> None:
    store_test_pin(project_tmp, CURATOR, max_attempts=limit)
    console = ScriptedConsole(*[f"wrong pin {n:03d}" for n in range(12)])
    with pytest.raises(CuratorPinError):
        _vault(project_tmp, max_attempts=limit).verify(console, curator_id=CURATOR, action="x")
    assert len(console.prompts) == limit


def test_attempt_limit_below_one_is_refused(project_tmp: Path) -> None:
    with pytest.raises(CuratorPinError):
        _vault(project_tmp, max_attempts=0)


def test_minimum_length_is_a_setting(project_tmp: Path) -> None:
    secrets_dir(project_tmp)
    with pytest.raises(CuratorPinError, match="PIN must be"):
        _vault(project_tmp, min_length=16).set_pin(
            ScriptedConsole(TEST_PIN, TEST_PIN), curator_id=CURATOR
        )


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits")
def test_a_group_readable_pin_file_is_refused(project_tmp: Path) -> None:
    store_test_pin(project_tmp, CURATOR)
    (project_tmp / PIN_FILE).chmod(0o640)
    with pytest.raises(CuratorPinError, match="permissions"):
        _vault(project_tmp).verify(ScriptedConsole(TEST_PIN), curator_id=CURATOR, action="x")


def test_the_pin_file_must_not_be_a_symbolic_link(project_tmp: Path) -> None:
    store_test_pin(project_tmp, CURATOR)
    target = project_tmp / PIN_FILE
    real = project_tmp / "real-pin"
    real.write_bytes(target.read_bytes())
    target.unlink()
    try:
        target.symlink_to(real)
    except OSError:
        pytest.skip("symbolic links are not available on this host")
    with pytest.raises(CuratorPinError):
        _vault(project_tmp).verify(ScriptedConsole(TEST_PIN), curator_id=CURATOR, action="x")


# --- property: the attempt budget -------------------------------------------------------


class _MemoryVault(PinVault):
    """Labelled test double: the stored PIN is held in memory so each example stays cheap."""

    stored: StoredPin

    def _stored(self) -> StoredPin:
        return self.stored


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    entries=st.lists(
        st.sampled_from([TEST_PIN, "wrong pin one", "wrong pin two", "short", "", "x" * 200]),
        max_size=14,
    ),
    limit=st.integers(min_value=1, max_value=4),
    runs=st.integers(min_value=1, max_value=5),
)
def test_property_the_budget_is_never_exceeded_and_only_the_pin_unlocks(
    project_tmp: Path, entries: list[str], limit: int, runs: int
) -> None:
    secrets_dir(project_tmp)
    for leftover in (project_tmp / ".secrets").glob("curator-pin.attempt-*"):
        leftover.unlink()
    vault = _MemoryVault(
        ProjectPaths(project_tmp), PIN_FILE, max_attempts=limit, min_length=8, cost=CHEAP_PIN_COST
    )
    vault.stored = parse_pin_line(_line())
    console = ScriptedConsole(*entries)

    # Reference model of the documented behaviour.
    remaining, position, expected = limit, 0, []
    for _ in range(runs):
        failed, outcome = 0, False
        while remaining > 0:
            remaining -= 1  # the slot is spent before the PIN is read
            if position >= len(entries):
                break
            entered = entries[position]
            position += 1
            if entered == TEST_PIN:
                remaining, outcome = limit, True
                break
            failed += 1
            if failed >= limit:
                break
        expected.append(outcome)

    actual = []
    for _ in range(runs):
        try:
            vault.verify(console, curator_id=CURATOR, action="x")
            actual.append(True)
        except CuratorPinError:
            actual.append(False)
    assert actual == expected
    assert len(console.prompts) == position
    # Never more than ``limit`` reads since the last success, and none while locked.
    assert len(_slots(project_tmp)) <= limit


# --- real console -----------------------------------------------------------------------


class _Stream:
    def __init__(self, tty: bool) -> None:
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


@pytest.mark.parametrize(
    ("stdin_tty", "stdout_tty", "expected"),
    [
        (True, True, True),
        (False, True, False),
        (True, False, False),
        (False, False, False),
    ],
)
def test_system_console_needs_both_streams_to_be_terminals(
    monkeypatch: pytest.MonkeyPatch, stdin_tty: bool, stdout_tty: bool, expected: bool
) -> None:
    monkeypatch.setattr(sys, "stdin", _Stream(stdin_tty))
    monkeypatch.setattr(sys, "stdout", _Stream(stdout_tty))
    assert SystemConsole().is_interactive() is expected


def test_system_console_never_falls_back_to_reading_a_pipe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import getpass
    import io

    def echoing_fallback(prompt: str = "", stream: object = None) -> str:
        import warnings

        warnings.warn("no tty", getpass.GetPassWarning, stacklevel=1)
        return "piped-pin-value"

    monkeypatch.setattr(sys, "stdin", io.StringIO("piped-pin-value\n"))
    monkeypatch.setattr(pin_module.getpass, "getpass", echoing_fallback)
    with pytest.raises(CuratorPinError, match="no secure terminal prompt"):
        SystemConsole().read_secret("PIN: ")
