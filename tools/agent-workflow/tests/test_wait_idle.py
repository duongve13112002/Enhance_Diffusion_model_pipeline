"""n7idle: the `wait_idle_minutes` role key of every backend, the validator and the worker-side progress markers."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_agy import agy
from test_cli_worker_codex import cb

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import tool_marks  # noqa: E402
import wait_idle  # noqa: E402

BAD_VALUES = [
    0,
    -1,
    0.0,
    -0.5,
    "3",
    None,
    True,
    False,
    [3],
    {"v": 3},
    math.nan,
    math.inf,
    -math.inf,
    10**400,
]


@given(
    st.one_of(
        st.integers(),
        st.floats(allow_nan=True, allow_infinity=True),
        st.booleans(),
        st.text(),
        st.none(),
        st.lists(st.integers()),
    )
)
def test_validator_accepts_exactly_positive_finite_numbers(value: Any) -> None:
    expected = False
    if not isinstance(value, bool) and isinstance(value, (int, float)):
        try:
            expected = math.isfinite(float(value)) and float(value) > 0
        except OverflowError:
            expected = False  # an int too large for a float
    if expected:
        assert wait_idle.minutes(value) == float(value)
    else:
        with pytest.raises(ValueError, match="positive finite number of minutes"):
            wait_idle.minutes(value)


@pytest.mark.parametrize("bad", BAD_VALUES)
def test_validator_refusals(bad: Any) -> None:
    with pytest.raises(ValueError):
        wait_idle.minutes(bad)


def test_validator_accepts_non_default_values() -> None:
    assert (
        wait_idle.minutes(0.25) == 0.25
        and wait_idle.minutes(45) == 45.0
        and wait_idle.KEY == "wait_idle_minutes"
    )


@pytest.mark.parametrize(
    "name", ["worker_profiles.json", "agy_profiles.json", "codex_profiles.json"]
)
def test_every_committed_role_carries_the_peer_value(name: str) -> None:
    raw = json.loads((TOOLS / name).read_text(encoding="utf-8"))
    roles = raw.get("roles", raw)
    assert roles and all(role["wait_idle_minutes"] == 3 for role in roles.values()), name


def test_agy_role_requires_a_valid_value() -> None:
    profile = json.loads(agy.CONFIG.read_text(encoding="utf-8"))
    role = dict(profile["roles"]["agy-dev"], model="model", effort="high")
    assert agy.validate_role(role)["wait_idle_minutes"] == 3
    assert (
        agy.validate_role({**role, "wait_idle_minutes": 0.5})["wait_idle_minutes"] == 0.5
    )  # override
    assert "wait_idle_minutes" in agy.ROLE_KEYS
    missing = {k: v for k, v in role.items() if k != "wait_idle_minutes"}
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_role(missing)
    for bad in BAD_VALUES:
        with pytest.raises(ValueError):
            agy.validate_role({**role, "wait_idle_minutes": bad})


def test_codex_role_requires_a_valid_value() -> None:
    profile = json.loads(cb.CONFIG.read_text(encoding="utf-8"))
    role = dict(profile["roles"]["codex-dev"], model="model-x", effort="high")
    assert cb.validate_role("codex-dev", role)["wait_idle_minutes"] == 3
    assert (
        cb.validate_role("codex-dev", {**role, "wait_idle_minutes": 12})["wait_idle_minutes"] == 12
    )
    missing = {k: v for k, v in role.items() if k != "wait_idle_minutes"}
    with pytest.raises(SystemExit, match="missing field 'wait_idle_minutes'"):
        cb.validate_role("codex-dev", missing)
    for bad in BAD_VALUES:
        with pytest.raises(SystemExit, match="wait_idle_minutes"):
            cb.validate_role("codex-dev", {**role, "wait_idle_minutes": bad})


def test_stored_agy_role_keeps_its_threshold_when_the_profile_changes() -> None:
    """The permission comparison of a stored worker excludes the idle threshold (not a permission, a start value)."""
    source = (TOOLS / "agy_backend.py").read_text(encoding="utf-8")
    start = source.index("unbound = {")
    block = source[start : source.index("}", start) + 1]
    assert '"wait_idle_minutes"' in block
    assert "# not permissions" in source[start : start + len(block) + 40]


# --- tool_marks and the ctx_nudge hook -------------------------------------------------------------------------------


def test_marker_lifecycle(tmp_path: Path) -> None:
    job = tmp_path
    event = {"tool_use_id": "toolu_A/1", "tool_name": "Bash", "tool_input": {"command": "x"}}
    other = {
        "tool_name": "Read",
        "tool_input": {"file_path": "a"},
    }  # no id: a digest of name and input
    tool_marks.mark_tool(job, event, running=True)
    tool_marks.mark_tool(job, other, running=True)
    assert len(tool_marks.running_tools(job)) == 2
    tool_marks.mark_tool(job, event, running=False)
    assert tool_marks.running_tools(job) == [
        tool_marks.TOOL_MARK_PREFIX + tool_marks.tool_key(other)
    ]
    tool_marks.clear_tools(job)
    assert tool_marks.running_tools(job) == []
    (job / "tool-running.").write_text("", encoding="utf-8")  # not a marker name: left alone
    (job / "keep.txt").write_text("", encoding="utf-8")
    tool_marks.clear_tools(job)
    assert (job / "keep.txt").exists() and (job / "tool-running.").exists()
    assert tool_marks.running_tools(tmp_path / "missing") == []
    tool_marks.touch_progress(tmp_path / "missing")  # never raises


def test_job_dir_must_be_an_absolute_existing_folder(tmp_path: Path) -> None:
    assert tool_marks.job_dir(str(tmp_path)) == tmp_path
    for bad in (None, "", "relative/dir", str(tmp_path / "nope"), 5):
        assert tool_marks.job_dir(bad) is None


def hook(tmp_path: Path, event: dict[str, Any], *args: str) -> subprocess.CompletedProcess[str]:
    script = TOOLS / "hooks" / "ctx_nudge.py"
    return subprocess.run(
        [sys.executable, "-B", "-I", str(script), "--state-dir", str(tmp_path / "state"), *args],
        input=json.dumps(event), capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip


def test_hook_flow_pre_post_failure_and_stop(tmp_path: Path) -> None:
    job = tmp_path / "job"
    job.mkdir()
    base = ["--job-dir", str(job)]
    call = {
        "session_id": "s1",
        "tool_use_id": "toolu_1",
        "tool_name": "Bash",
        "tool_input": {"command": "c"},
    }
    assert hook(tmp_path, call, *base, "--tool-mark", "start").stdout == ""
    assert (
        tool_marks.running_tools(job) and not (job / tool_marks.PROGRESS_NAME).exists()
    )  # start never stamps
    done = hook(
        tmp_path,
        call,
        *base,
        "--thresholds",
        "off",
        "--loop-window",
        "0",
        "--inbox-dir",
        str(tmp_path / "in"),
    )
    assert (
        done.returncode == 0 and tool_marks.running_tools(job) == []
    )  # PostToolUse ends the marker ...
    assert (job / tool_marks.PROGRESS_NAME).exists()  # ... after stamping progress
    (job / tool_marks.PROGRESS_NAME).unlink()
    hook(tmp_path, call, *base, "--tool-mark", "start")
    assert hook(tmp_path, call, *base, "--tool-mark", "end").returncode == 0
    assert tool_marks.running_tools(job) == [] and (job / tool_marks.PROGRESS_NAME).exists()
    hook(tmp_path, call, *base, "--tool-mark", "start")
    hook(
        tmp_path, {"session_id": "s1"}, *base, "--tool-mark", "clear"
    )  # Stop carries no tool: clears all
    assert tool_marks.running_tools(job) == []


def test_hook_ignores_a_bad_job_dir_and_bad_input(tmp_path: Path) -> None:
    call = {"session_id": "s1", "tool_use_id": "t", "tool_name": "Bash", "tool_input": {}}
    for target in (str(tmp_path / "nope"), "relative", ""):
        done = hook(tmp_path, call, "--job-dir", target, "--tool-mark", "start")
        assert done.returncode == 0 and done.stdout == ""
    assert subprocess.run(  # not JSON on stdin: still exit 0, nothing created
        [sys.executable, "-B", "-I", str(TOOLS / "hooks" / "ctx_nudge.py"), "--job-dir", str(tmp_path), "--tool-mark", "start"],
        input="not json", capture_output=True, text=True, timeout=60, check=False,
    ).returncode == 0  # fmt: skip
    assert tool_marks.running_tools(tmp_path) == []
