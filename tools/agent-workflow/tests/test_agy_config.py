"""Operational override and refusal evidence; all native/provider effects doubled."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import agy_guard as guard
import pytest
from test_cli_worker_agy import agy, result
from test_cli_worker_agy import agy_world as agy_world


def resolved(w, mutate):
    cfg = copy.deepcopy(w.cfg)
    mutate(cfg)
    w.config.write_text(json.dumps(cfg), encoding="utf8")
    cfg = agy.load_config(w.config, root=w.root)
    ax = agy.resolve_worker(cfg, "agy-dev", w.root, w.cwd, "other", w.config, {})
    worker = {
        **w.worker,
        "agy": ax,
        "model": ax["settings"]["model"],
        "effort": ax["settings"]["effort"],
    }
    return ax, worker


@pytest.mark.parametrize(
    "field,value",
    [
        ("agy_command", "alternate-agy.exe"),
        ("scratch_dir", ".tmp/different-task"),
        ("venv_dir", "environments/worker"),
        ("env_allow", ["PROFILE_FLAG"]),
        ("extra_deny_paths", ["private-canary"]),
        ("shared_write_paths", [".tmp/alternate-slots"]),
        ("external_deny_paths", ["external-canary"]),
    ],
)
def test_runtime_path_and_environment_overrides_have_effect(agy_world, field, value):
    w = agy_world
    actual = (
        str(Path(w.cfg["runtime"]["agy_command"]).parent / value)
        if field == "agy_command"
        else [str(w.root / value[0])]
        if field == "external_deny_paths"
        else value
    )
    if field == "agy_command":
        Path(actual).write_bytes(b"owned alternate installation fixture; never executed")
    ax, worker = resolved(w, lambda cfg: cfg["runtime"].__setitem__(field, actual))
    if field == "agy_command":
        assert agy.build_command(worker, w.root / "brief.md", False)[0] == actual
    elif field == "scratch_dir":
        scratch = Path(ax["scratch"])
        assert scratch.parent == w.cwd / value
        env = agy.child_env(worker, {"TEMP": "ambient", "HF_HOME": "ambient"})
        assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == str(scratch)
        assert env["HF_HOME"] == str(scratch / "cache/hf_home")
        assert env["XDG_CACHE_HOME"] == str(scratch / "cache/xdg_cache_home")
    elif field == "venv_dir":
        assert agy.child_env(worker, {})["PATH"].startswith(str(w.root / value))
    elif field == "env_allow":
        assert agy.child_env(worker, {"PROFILE_FLAG": "observed"})["PROFILE_FLAG"] == "observed"
    elif field == "extra_deny_paths":
        with pytest.raises(ValueError, match="denies"):
            guard.path_target(str(w.cwd / "private-canary/x"), ax, False)
    elif field == "shared_write_paths":
        assert guard.path_target(str(w.root / ".tmp/alternate-slots/x"), ax, True)
        with pytest.raises(ValueError):
            guard.path_target(str(w.root / ".tmp/pm-state/test-slots/x"), ax, True)
    else:
        settings = agy.module("agy_hooks").settings(ax)
        assert f"read_file({Path(actual[0]).as_posix()})" in settings["permissions"]["deny"]


def test_check_deadline_and_version_overrides_reach_native_double(agy_world, monkeypatch):
    w = agy_world
    _ax, worker = resolved(
        w, lambda cfg: cfg["runtime"].update(check_timeout_seconds=17, tested_agy_version="1.9.2")
    )
    monkeypatch.setattr(agy, "qualification", lambda *a: {})
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout="agy 1.9.2")

    agy.preflight(worker, runner=run)
    assert calls[0][1]["timeout"] == 17 and calls[0][0][-1] == "--version"
    with pytest.raises(ValueError, match="version"):
        agy.preflight(
            worker, runner=lambda *a, **kw: SimpleNamespace(returncode=0, stdout="agy 1.9.3")
        )


def test_platform_override_changes_admission_without_mutating_shared_sys(agy_world, monkeypatch):
    w = agy_world
    cfg = copy.deepcopy(w.cfg)
    cfg["runtime"]["platform"] = "simulated-platform"
    with pytest.raises(ValueError, match="platform"):
        agy.resolve_worker(cfg, "agy-dev", w.root, w.cwd, "worker", w.config, {})
    monkeypatch.setattr(agy, "RUNTIME_PLATFORM", "simulated-platform")
    with pytest.raises(ValueError, match="unsupported"):
        agy.resolve_worker(cfg, "agy-dev", w.root, w.cwd, "worker", w.config, {})


def test_output_and_depth_overrides_bound_actual_parser(agy_world):
    w = agy_world
    ax, _ = resolved(w, lambda cfg: cfg["runtime"].update(max_output_bytes=7))
    with pytest.raises(ValueError, match="byte"):
        agy.parse_log(result(), ax, 0, None)
    ax, _ = resolved(w, lambda cfg: cfg["runtime"]["hooks"].update(max_depth=2))
    with pytest.raises(ValueError, match="depth"):
        agy.parse_log(result(extra={"nested": {"value": 1}}), ax, 0, None)


@pytest.mark.parametrize(
    "field,value",
    [
        ("policy_dir", ".tmp/host-hook-state"),
        ("hook_name", "alternate-guard"),
        ("timeout_seconds", 13),
    ],
)
def test_hook_declaration_overrides_have_effect(agy_world, field, value):
    w = agy_world
    ax, worker = resolved(w, lambda cfg: cfg["runtime"]["hooks"].__setitem__(field, value))
    policy = agy.module("agy_hooks").prepare(worker)
    table = json.loads((w.cwd / ".agents/hooks.json").read_text("utf8"))
    if field == "policy_dir":
        assert policy.parent == w.root / value
    elif field == "hook_name":
        assert list(table) == [value]
    else:
        assert (
            table[ax["config"]["runtime"]["hooks"]["hook_name"]]["PreToolUse"][0]["hooks"][0][
                "timeout"
            ]
            == value
        )


def test_guard_policy_path_override_is_hashed(agy_world):
    w = agy_world
    original = agy.guard_digest(w.cfg, w.root)
    path = w.root / "policy/custom.json"
    path.parent.mkdir()
    path.write_text("{}", encoding="utf8")
    ax, _ = resolved(
        w, lambda cfg: cfg["runtime"]["hooks"].update(guard_config="policy/custom.json")
    )
    assert agy.guard_digest(ax["config"], w.root) != original


def test_input_limit_override_is_enforced_by_receipt_reader(agy_world):
    w = agy_world
    _ax, worker = resolved(w, lambda cfg: cfg["runtime"]["hooks"].update(max_input_bytes=4))
    policy = w.root / "policy.json"
    receipts = policy.with_suffix(".receipts")
    receipts.mkdir()
    (receipts / "one.json").write_text('{"large":"receipt"}', encoding="utf8")
    with pytest.raises(ValueError, match="byte"):
        agy.module("agy_hooks").read_receipts(worker, policy)


def test_tool_schema_override_controls_admitted_argument_shape(agy_world):
    w = agy_world
    schema = {
        "path_key": "OwnedPath",
        "command_key": None,
        "required": ["OwnedPath"],
        "optional": [],
        "types": {"OwnedPath": "text"},
    }
    ax, _ = resolved(w, lambda cfg: cfg["runtime"]["tool_schemas"].__setitem__("read_file", schema))
    assert (
        guard.decide(
            {"toolCall": {"name": "read_file", "args": {"OwnedPath": str(w.cwd / "README.md")}}}, ax
        )["decision"]
        == "allow"
    )
    with pytest.raises(ValueError, match="shape"):
        guard.decide(
            {"toolCall": {"name": "read_file", "args": {"AbsolutePath": str(w.cwd / "README.md")}}},
            ax,
        )


def test_role_access_tool_report_and_print_timeout_overrides_have_effect(agy_world):
    w = agy_world
    ax, worker = resolved(
        w,
        lambda cfg: cfg["roles"]["agy-dev"].update(
            access="readonly",
            report_paths=["tasks/custom-report.txt"],
            allowed_tools=["read_file", "write_file"],
            print_timeout_minutes=12,
        ),
    )
    command = agy.build_command(worker, w.root / "brief.md", False)
    assert "--mode" not in command and command[command.index("--print-timeout") + 1] == "12m"
    assert guard.path_target(str(w.cwd / "tasks/custom-report.txt"), ax, True)
    with pytest.raises(ValueError):
        guard.path_target(str(w.cwd / "src/source.py"), ax, True)
    with pytest.raises(ValueError, match="allowlist"):
        guard.decide(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "echo safe"}}}, ax
        )


def test_qualification_path_override_selects_exact_record(agy_world, monkeypatch):
    w = agy_world
    ax, _ = resolved(
        w,
        lambda cfg: cfg["runtime"].update(qualification_file=".tmp/host-qualification/record.json"),
    )
    paths = []

    def read(path, *a):
        paths.append(path)
        raise ValueError("labelled absent qualification")

    monkeypatch.setattr(agy, "read_json", read)
    with pytest.raises(ValueError):
        agy.qualification(ax)
    assert paths == [w.root / ".tmp/host-qualification/record.json"]


def test_cache_warning_threshold_override_changes_actual_warning(agy_world):
    w = agy_world
    ax, _ = resolved(w, lambda cfg: cfg["usage"].update(cache_warn_ratio=0.9))
    assert agy.module("usage_snapshot").cache_warning(
        2, 100, 60, ax["config"]["usage"]["cache_warn_ratio"]
    )
    assert agy.module("usage_snapshot").cache_warning(2, 100, 60, 0.2) is None


def test_private_config_paths_refuse_before_open(agy_world, monkeypatch):
    def never_open(*a, **kw):
        raise AssertionError("private file opened")

    monkeypatch.setattr(Path, "open", never_open)
    original_stat = Path.stat

    def no_private_metadata(path, *args, **kwargs):
        if ".secrets" in path.parts:
            raise AssertionError("private path inspected before refusal")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", no_private_metadata)
    with pytest.raises(ValueError, match="protected"):
        agy.read_json(agy_world.root / ".secrets/fixture.json", 100, 4)
    with pytest.raises(ValueError, match="project-local"):
        agy.load_config(agy_world.root.parent / "outside.json", root=agy_world.root)


def test_inherited_powershell_module_path_is_dropped_and_cannot_be_allowlisted(
    agy_world, monkeypatch
):
    w = agy_world
    monkeypatch.setenv("pSmOdUlEpAtH", "owned-untrusted-module-canary")
    assert not any(
        key.upper() == "PSMODULEPATH" for key in agy.child_env(w.worker, dict(os.environ))
    )
    observed = []
    monkeypatch.setattr(agy, "qualification", lambda ax: None)
    agy.preflight(
        w.worker,
        runner=lambda *a, **kw: (
            observed.append(kw["env"]) or SimpleNamespace(returncode=0, stdout="1.5.3")
        ),
    )
    assert not any(key.upper() == "PSMODULEPATH" for key in observed[0])
    assert observed[0]["TEMP"] == str(w.root / w.cfg["runtime"]["acl"]["state_dir"])
    rt = copy.deepcopy(w.cfg["runtime"])
    rt["env_allow"].append("pSmOdUlEpAtH")
    with pytest.raises(ValueError, match="env_allow"):
        agy.validate_runtime(rt)


@pytest.mark.parametrize("section", ["hooks", "acl", "tool_schemas", "command_policy"])
def test_nested_required_fields_are_never_defaulted(agy_world, section):
    for key in agy_world.cfg["runtime"][section]:
        rt = copy.deepcopy(agy_world.cfg["runtime"])
        rt[section].pop(key)
        with pytest.raises(ValueError):
            agy.validate_runtime(rt)


@pytest.mark.parametrize(
    "field,value",
    [
        ("env_allow", ["ANTHROPIC_BASE_URL"]),
        ("max_output_bytes", True),
        ("check_timeout_seconds", 0),
        ("external_deny_paths", []),
        ("scratch_dir", "src/temp"),
        ("venv_dir", "../env"),
    ],
)
def test_invalid_operational_values_are_refused(agy_world, field, value):
    rt = copy.deepcopy(agy_world.cfg["runtime"])
    rt[field] = value
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)
