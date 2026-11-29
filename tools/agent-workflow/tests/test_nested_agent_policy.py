"""Decision 772 properties and configuration effects. Commands are parsed only."""

from __future__ import annotations

import faulthandler
import json
import multiprocessing
import shutil
import subprocess
import sys
import time
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import agent_names
import guard_config as gc
import nested_agent as nested
import process_guard
import pytest
import shell_targets
from hypothesis import given
from hypothesis import strategies as st
from nested_agent_cases import (
    MARKER,
    PROGRAMS,
    PS_PREFIXES,
    QUOTE_FAMILIES,
    encoded,
    lint_module_cases,
    read_only_cases,
)

TOOLS = Path(__file__).resolve().parents[1]
NATIVE_SHELLS = ("PowerShell", "Bash")
PATTERN_PROBE_TIMEOUT_SECONDS = 30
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


@given(st.sampled_from(QUOTE_FAMILIES), st.data())
def test_powershell_quote_members_are_interchangeable(family: str, data: st.DataObject) -> None:
    left = data.draw(st.sampled_from(family))
    right = data.draw(st.sampled_from(family))
    source = f"& {left}{MARKER}{right}"
    parsed = process_guard._parse(source, "ps")
    assert parsed.segments[0].words == [MARKER]
    assert MARKER in agent_names.program_names(source)
    if left != family[0] or right != family[0]:
        output = f"echo {left}{MARKER}{right}"
        assert nested.mask_data(output, ["output"]) == output


@given(
    st.sampled_from(PS_PREFIXES),
    st.sampled_from(["EncodedCommand"[:i] for i in range(1, len("EncodedCommand") + 1)]),
)
def test_powershell_option_prefixes_agree_across_launch_options(prefix: str, spelling: str) -> None:
    marker = "Write-Output SAFE_MARKER"
    args = [f"{prefix}{spelling}:{encoded(marker)}"]
    assert process_guard._decode_encoded(args, True, strict=True) == marker
    assert process_guard._inner_command([f"{prefix}Co:Write-Output", "SAFE_MARKER"], "ps") == marker
    assert process_guard._inner_command([f"{prefix}F", "fixture.ps1"], "ps") is None


@given(
    st.text(alphabet="abc", max_size=10),
    st.lists(st.sampled_from(("a", "ab", "?", "*", "**", "[ab]", "[!c]")), max_size=6),
    st.lists(st.sampled_from(("a", "?", "*", "[a-c]")), max_size=4),
    st.lists(st.sampled_from(("b", "?", "*", "[b-c]")), max_size=4),
)
def test_pattern_alternatives_agree_with_independent_globs(
    name: str, tail: list[str], left: list[str], right: list[str]
) -> None:
    arms = ("".join(left), "".join(right))
    suffix = "".join(tail)
    pattern = "{" + ",".join(arms) + "}" + suffix
    atoms, jumps = nested.pattern_atoms(pattern)
    assert nested.matches_pattern(name, atoms, jumps) == any(
        fnmatchcase(name, arm + suffix) for arm in arms
    )


def test_nested_brace_arms_and_executable_suffixes() -> None:
    assert nested.pattern_hit("{x,{work,w}flow}-m[a-z]rker.py.exe", {MARKER})
    assert not nested.pattern_hit("{x,{wor,w}flow}-m[a-z]rker.py.exe", {MARKER})
    assert not nested.pattern_hit("{x,work*flow-marker.py", {MARKER})


def check_pattern_budget(shell: str, lookup: str) -> None:
    faulthandler.enable()
    profile = {**MENTIONS, "nested_agent_programs": [MARKER]}
    bound = gc.load()["max_command_chars"]
    prefix = f"{lookup}'{{work,mark}}"
    suffix = "z'"
    former_backtracking_shape = prefix + "*" * (bound - len(prefix) - len(suffix)) + suffix
    branched_shape = f"{lookup}'" + "{*,*}" * 40 + "z'"
    # Pin the whole boundary path, including the shell walk and name scan.
    start = time.perf_counter()
    for command in (former_backtracking_shape, branched_shape):
        assert not denied(command, profile, max_chars=bound, shells=[shell])
    assert time.perf_counter() - start < 2.0


@pytest.mark.parametrize("shell", NATIVE_SHELLS)
@pytest.mark.parametrize("lookup", ["", "Get-Command "])
def test_pattern_budget_at_worker_command_bound(shell: str, lookup: str) -> None:
    context = multiprocessing.get_context("spawn")
    probe = context.Process(target=check_pattern_budget, args=(shell, lookup))
    probe.start()
    try:
        probe.join(PATTERN_PROBE_TIMEOUT_SECONDS)
        assert probe.exitcode == 0, "pattern probe failed or reached its wall-clock deadline"
    finally:
        if probe.is_alive():
            probe.kill()
            probe.join(PATTERN_PROBE_TIMEOUT_SECONDS)
        probe.close()


@pytest.mark.parametrize("grammar,command", read_only_cases())
def test_read_only_grammar_profile_override(grammar: str, command: str) -> None:
    baseline = {
        **PROFILE,
        "nested_agent_programs": [MARKER],
        "nested_agent_exemptions": ["output"],
    }
    assert denied(command, agent_names.policy(baseline))
    profile = {**baseline, "nested_agent_exemptions": [grammar]}
    assert not denied(command, agent_names.policy(profile))
    profile["nested_agent_exemptions"] = [f"{grammar}_typo"]
    with pytest.raises(ValueError, match="nested_agent_exemptions"):
        agent_names.policy(profile)


@pytest.mark.parametrize("grammar,tool,command", lint_module_cases())
def test_lint_module_profile_override(grammar: str, tool: str, command: str) -> None:
    profile = {**PROFILE, "nested_agent_programs": [MARKER]}
    for enabled in ([tool], [grammar]):
        profile["nested_agent_exemptions"] = enabled
        assert denied(command, agent_names.policy(profile), project_python=sys.executable)
    profile["nested_agent_exemptions"] = [grammar, tool]
    assert not denied(command, agent_names.policy(profile), project_python=sys.executable)
    if grammar == "venv_python_lint_paths":
        assert denied(command, agent_names.policy(profile), project_python=None)
    profile["nested_agent_exemptions"] = [f"{grammar}_typo", tool]
    with pytest.raises(ValueError, match="nested_agent_exemptions"):
        agent_names.policy(profile)


@given(
    st.sampled_from(("ruff check", "ruff format --check", "ruff format --diff", "mypy")),
    st.lists(
        st.sampled_from(("--strict", "--statistics", "--no-incremental", "--unknown", "--")),
        max_size=4,
    ),
    st.booleans(),
)
def test_lint_module_reuses_direct_option_rules(
    tool: str, options: list[str], no_bytecode: bool
) -> None:
    command = " ".join([tool, *options, MARKER])
    profile = {**PROFILE, "nested_agent_programs": [MARKER]}
    prefix = "python -B -m" if no_bytecode else "python -m"
    assert denied(command, profile) == denied(f"{prefix} {command}", profile)


@pytest.mark.parametrize(
    "command,refused",
    [
        ("ruff format --check {file}", False),
        ("ruff format --diff {file}", False),
        ("ruff check {file}", False),
        ("mypy --strict {file}", False),
        ('"{venv}" -B -m ruff check {file}', False),
        ('"{venv}" -B -m ruff format --check {file}', False),
        ('"{venv}" -B -m mypy --strict {file}', False),
        ("pytest {file}", False),
        ("python -m pytest {file}", False),
        ('"{venv}" -B tools/agent-workflow/test_slot.py -- "{venv}" -m pytest {file}', True),
        ("git diff -- {file}", False),
        ("git show HEAD:{file}", False),
        ("git log -n 5 -- {file}", False),
    ],
)
def test_footer_commands_on_dispatcher(command: str, refused: bool) -> None:
    cfg = gc.load()
    command = command.format(
        file="tools/agent-workflow/cli_worker.py", venv=Path(sys.executable).as_posix()
    )
    if refused:
        with pytest.raises(nested.DenialError, match="starts or names"):
            nested.check_worker_shell(command, cfg["worker_runtime"], cfg)
    else:
        nested.check_worker_shell(command, cfg["worker_runtime"], cfg)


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
