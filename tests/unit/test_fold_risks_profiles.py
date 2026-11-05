"""The T-FOLD-RISKS derived profiles: the call window of the Haiku arm (no model call)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "r3_a0" / "fold_risks_profiles.py"


def load_script() -> Any:
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec = importlib.util.spec_from_file_location("fold_risks_profiles_under_test", SCRIPT)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPT.parent))
    return module


PROFILES = load_script()


def test_the_first_window_keeps_the_arm_files_and_a_named_window_gets_its_own() -> None:
    assert PROFILES.window_paths("") == (PROFILES.LEDGER_NAME, PROFILES.EVIDENCE_DIRECTORY)
    ledger, evidence = PROFILES.window_paths("probe-2")
    assert ledger == "./runs/claude-provider/call-ledger-fold-risks-probe-2.sqlite3"
    assert evidence == "./runs/claude-provider/evidence-fold-risks-probe-2"


@pytest.mark.parametrize("name", ["Probe", "a b", "a/b", "../x", "-a", "a-", "a--b", "a.b"])
def test_a_window_name_that_could_leave_the_ledger_directory_is_refused(name: str) -> None:
    with pytest.raises(SystemExit, match="--window must be"):
        PROFILES.window_paths(name)


def test_the_haiku_profile_of_a_window_carries_its_own_ledger_and_ceiling() -> None:
    first = PROFILES.build_profile(ROOT, "haiku", 50)
    second = PROFILES.build_profile(ROOT, "haiku", 60, "probe-2")
    assert first["claude"]["ledger"]["path"] == PROFILES.LEDGER_NAME
    assert first["claude"]["ledger"]["max_successful_calls"] == 50
    ledger = second["claude"]["ledger"]
    assert ledger["path"].endswith("call-ledger-fold-risks-probe-2.sqlite3")
    assert ledger["max_successful_calls"] == 60
    assert set(ledger["role_limits"].values()) == {60}
    assert second["claude"]["evidence_directory"].endswith("evidence-fold-risks-probe-2")
    assert second["requirement_planner"]["edit_fold_check"]["mode"] == "cross_check"
