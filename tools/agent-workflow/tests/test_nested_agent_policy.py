"""Decision 772 properties and configuration effects. Commands are parsed only."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import agent_names
import guard_config as gc
import nested_agent as nested
import pytest
import shell_targets
from hypothesis import given
from hypothesis import strategies as st
from nested_agent_cases import PROGRAMS

TOOLS = Path(__file__).resolve().parents[1]
NATIVE_SHELLS = ("PowerShell", "Bash")
PROFILE: dict[str, Any] = {
    "nested_agent_programs": list(PROGRAMS),
    "match_scope": agent_names.LAUNCH,
    "nested_agent_exemptions": sorted(agent_names.EXEMPTIONS),
}
MENTIONS = {**PROFILE, "match_scope": agent_names.MENTIONS, "nested_agent_exemptions": []}


def check(command: object, profile: dict[str, Any], **overrides: Any) -> None:
    options = {
        "shells": NATIVE_SHELLS,
        "launchers": ["test_slot.py"],
        "max_chars": 8191,
        "max_operators": 256,
        **overrides,
    }
    nested.check(command, profile, **options)


def denied(command: object, profile: dict[str, Any], **overrides: Any) -> bool:
    try:
        check(command, profile, **overrides)
    except nested.DenialError:
        return True
    return False


@given(
    st.sampled_from(PROGRAMS),
    st.lists(
        st.sampled_from(
            (
                "cmd /c {}",
                "pwsh -c {}",
                "bash -c {}",
                "env MODE=test {}",
                "timeout 1 {}",
                "xargs {}",
                "echo safe; {}",
            )
        ),
        max_size=4,
    ),
)
def test_every_supported_nested_wrapper_denies_in_both_scopes(
    name: str, wrappers: list[str]
) -> None:
    for wrapper in wrappers:
        name = wrapper.format(name)
    assert denied(name, MENTIONS)
    assert denied(name, PROFILE)


@given(
    st.one_of(
        st.text(max_size=100),
        st.builds(
            "{} {}".format,
            st.sampled_from(("echo", "rg", "git diff --", "runner", "pytest -k")),
            st.sampled_from(PROGRAMS),
        ),
    )
)
def test_launch_is_a_subset_of_mentions(command: str) -> None:
    launch = denied(command, PROFILE)
    mentions = denied(command, MENTIONS)
    assert not launch or mentions
    if mentions and not launch:
        assert nested.mask_data(command, PROFILE["nested_agent_exemptions"]) != command


@given(st.one_of(st.text(max_size=180), st.none(), st.integers(), st.lists(st.text(), max_size=2)))
def test_inspection_has_only_verdicts(command: object) -> None:
    assert isinstance(denied(command, PROFILE), bool)


@given(st.text())
def test_unicode_normal_form_is_idempotent(text: str) -> None:
    folded = agent_names.normal_part(text)
    assert agent_names.normal_part(folded) == folded


@given(st.sampled_from(PROGRAMS))
def test_nondefault_name_list_changes_only_its_own_verdict(name: str) -> None:
    alternate = {**PROFILE, "nested_agent_programs": ["test-alternate"]}
    assert denied(name, PROFILE) and not denied(name, alternate)
    assert denied("test-alternate", alternate) and not denied("test-alternate", PROFILE)


@pytest.mark.parametrize(
    "exc", [RecursionError, MemoryError, ImportError, SystemExit, KeyboardInterrupt]
)
def test_parser_failure_returns_a_denial(
    monkeypatch: pytest.MonkeyPatch, exc: type[BaseException]
) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise exc("synthetic walker failure")

    monkeypatch.setattr(shell_targets, "walk", fail)
    with pytest.raises(nested.DenialError, match="inspection failed"):
        check("echo safe", PROFILE)


def test_launch_scope_override_and_exemption_override() -> None:
    assert not denied("rg claude .", PROFILE)
    assert denied("rg claude .", MENTIONS)
    override = {**PROFILE, "nested_agent_exemptions": ["output"]}
    assert denied("rg claude .", override)
    assert not denied("echo claude", override)


def test_nondefault_launcher_changes_wildcard_verdict() -> None:
    profile = {**PROFILE, "nested_agent_programs": ["example-tool"]}
    command = "python alternate_slot.py -- example?tool"
    assert denied(command, profile, launchers=["alternate_slot.py"])
    assert not denied(command, profile, launchers=["test_slot.py"])


def test_worker_bounds_apply_to_original_payload() -> None:
    command = "echo 'alpha;beta;gamma'"
    assert not denied(command, PROFILE, max_operators=2)
    assert denied(command, PROFILE, max_operators=1)
    assert not denied(command, PROFILE, max_chars=len(command))
    assert denied(command, PROFILE, max_chars=len(command) - 1)


@pytest.mark.parametrize("key", agent_names.POLICY_FIELDS)
def test_missing_required_policy_key_denies_loading(key: str) -> None:
    with pytest.raises(ValueError, match=key):
        agent_names.policy({k: v for k, v in PROFILE.items() if k != key})


@pytest.mark.parametrize(
    "key,value",
    [("match_scope", x) for x in (None, "launches", "LAUNCH", ["launch"])]
    + [("nested_agent_exemptions", x) for x in (None, [], ["unknown"], ["output", "output"])]
    + [("nested_agent_max_operators", x) for x in (None, 0, -1, True, "256")],
)
def test_claude_refuses_invalid_worker_admission_config(key: str, value: Any) -> None:
    raw = json.loads(gc.DEFAULT_PATH.read_text("utf-8"))
    raw["worker_runtime"][key] = value
    with pytest.raises(gc.ConfigError, match=key):
        gc.validate(raw)


@pytest.mark.parametrize("broken", ["agent_names.py", "nested_agent.py"])
def test_claude_import_crashes_exit_two_in_isolated_process(tmp_path: Path, broken: str) -> None:
    hooks = tmp_path / "tools" / "agent-workflow" / "hooks"
    hooks.mkdir(parents=True)
    for filename in (
        "tool_guard.py",
        "guard_config.py",
        "tool_health.py",
        "process_guard.py",
        "shell_targets.py",
        "agent_names.py",
        "nested_agent.py",
    ):
        shutil.copyfile(TOOLS / "hooks" / filename, hooks / filename)
    for filename in ("guard_config.json", "shared_file.py"):
        shutil.copyfile(TOOLS / filename, hooks.parent / filename)
    (hooks / broken).write_text('raise ImportError("owned import failure")\n', encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-I",
            str(hooks / "tool_guard.py"),
            "--git-mode",
            "worker",
            "--nested-only",
        ],
        cwd=tmp_path,
        input='{"tool_name":"Bash","tool_input":{"command":"echo safe"}}',
        encoding="utf-8",
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 2
    assert "BLOCKED by tool_guard" in result.stderr and "Traceback" not in result.stderr


@pytest.mark.parametrize("backend", ["agy", "claude", "codex"])
def test_d772_isolated_adapter_uses_only_canonical_pinned_hook_modules(
    backend: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for decoy in ("agent_names.py", "nested_agent.py", "shell_targets.py"):
        (tmp_path / decoy).write_text(
            'raise AssertionError("untrusted decoy imported")\n', encoding="utf-8"
        )
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-I",
            "-X",
            "faulthandler",
            str(Path(__file__).with_name("nested_agent_import_double.py")),
            backend,
        ],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=15,
    )
    imported = set(json.loads(result.stdout))
    assert {"hooks/agent_names.py", "hooks/nested_agent.py", "hooks/shell_targets.py"} <= imported
    if backend == "codex":
        from test_cli_worker_codex import cb

        assert imported <= set(cb.hook_module().TRUST_FILES)
    if backend == "agy":
        import agy_backend as agy

        files: set[str] = set()
        read = Path.read_bytes

        def capture(path: Path) -> bytes:
            if path.is_relative_to(TOOLS):
                files.add(path.relative_to(TOOLS).as_posix())
            return read(path)

        config = json.loads(read(TOOLS / "agy_profiles.json"))
        monkeypatch.setattr(Path, "read_bytes", capture)
        agy.guard_digest(config, TOOLS.parents[1])
        assert imported <= files
