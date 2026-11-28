"""Operational override and refusal evidence; all native/provider effects doubled."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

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
        ("read_only_paths", ["private-readonly"]),
        ("shared_write_paths", [".tmp/alternate-slots"]),
        ("external_deny_paths", ["external-canary"]),
    ],
)
def test_runtime_path_and_environment_overrides_have_effect(agy_world, field, value):
    w = agy_world
    actual = (
        str(Path(w.cfg["runtime"]["agy_command"]).parent / value)
        if field == "agy_command"
        else [*w.cfg["runtime"]["external_deny_paths"], str(w.root / value[0])]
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
    elif field == "read_only_paths":
        target = w.cwd / "private-readonly/x"
        assert guard.path_target(str(target), ax, False) == target.resolve()
        with pytest.raises(ValueError, match="read-only"):
            guard.path_target(str(target), ax, True)
        deny = agy.module("agy_hooks").settings(ax)["permissions"]["deny"]
        assert f"write_file({(w.cwd / value[0]).as_posix()})" in deny
        assert f"read_file({(w.cwd / value[0]).as_posix()})" not in deny
    elif field == "shared_write_paths":
        assert guard.path_target(str(w.root / ".tmp/alternate-slots/x"), ax, True)
        with pytest.raises(ValueError):
            guard.path_target(str(w.root / ".tmp/pm-state/test-slots/x"), ax, True)
    else:
        settings = agy.module("agy_hooks").settings(ax)
        assert f"read_file({Path(actual[-1]).as_posix()})" in settings["permissions"]["deny"]


@pytest.mark.parametrize(
    "value", ["missing", None, ".tmp/x", [".."], ["a/../b"], ["C:/outside"], ["a\\b"], [7], [""]]
)
def test_read_only_paths_missing_or_invalid_is_refused_at_load(agy_world, value):
    w = agy_world
    cfg = copy.deepcopy(w.cfg)
    if value == "missing":
        del cfg["runtime"]["read_only_paths"]
    else:
        cfg["runtime"]["read_only_paths"] = value
    w.config.write_text(json.dumps(cfg), encoding="utf8")
    with pytest.raises(ValueError):
        agy.load_config(w.config, root=w.root)


@pytest.mark.parametrize(
    "read_only,match",
    [
        ([".tmp/x/max", ".tmp/x/max"], "duplicate"),
        ([".tmp/x/max", ".TMP/x/MAX"], "duplicate"),
        ([".tmp/pm-state/test-slots"], "shared_write_paths"),  # equal to the grant
        ([".tmp/pm-state"], "shared_write_paths"),  # above the grant
        ([".TMP/PM-State"], "shared_write_paths"),
    ],
)
def test_read_only_paths_duplicate_or_covering_a_shared_grant_is_refused(
    agy_world, read_only, match
):
    w = agy_world
    cfg = copy.deepcopy(w.cfg)
    cfg["runtime"]["read_only_paths"] = read_only
    cfg["runtime"]["shared_write_paths"] = [".tmp/pm-state/test-slots"]
    w.config.write_text(json.dumps(cfg), encoding="utf8")
    with pytest.raises(ValueError, match=match):
        agy.load_config(w.config, root=w.root)


def test_committed_slot_cap_is_readable_but_a_write_is_a_protected_deny(agy_world):
    """Live A7/A8 (2026-11-28): `test_slot.py` run by agy must read the cap; no worker may write it."""
    w = agy_world
    rel = ".tmp/pm-state/test-slots/max"
    rt = w.ax["config"]["runtime"]
    assert rt["read_only_paths"] == [rel] and rel not in rt["extra_deny_paths"]
    for base in (w.root, w.cwd):
        limit = base / rel
        assert guard.path_target(str(limit), w.ax, False) == limit.resolve()
        with pytest.raises(ValueError) as caught:
            guard.path_target(str(limit), w.ax, True)
        assert guard.tc.classify(caught.value) == ("protected", "profile_read_only")
    deny = agy.module("agy_hooks").settings(w.ax)["permissions"]["deny"]
    for base in (w.root, w.cwd):
        assert f"write_file({(base / rel).as_posix()})" in deny
        assert f"read_file({(base / rel).as_posix()})" not in deny


def test_check_deadline_override_and_build_gate_reach_preflight(agy_world, monkeypatch):
    w = agy_world
    ax, worker = resolved(w, lambda cfg: cfg["runtime"].update(check_timeout_seconds=17))
    assert ax["config"]["runtime"]["check_timeout_seconds"] == 17
    monkeypatch.setattr(agy, "qualification", lambda *a: {})
    agy.preflight(
        worker
    )  # no `--version` call any more: the build gate hashes the executable instead
    Path(ax["config"]["runtime"]["agy_command"]).write_bytes(b"another build")
    with pytest.raises(ValueError, match=r"changed|build list"):
        agy.preflight(worker)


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


def test_input_limit_override_is_enforced_by_hook_input_reader(agy_world):
    ax, _worker = resolved(agy_world, lambda cfg: cfg["runtime"]["hooks"].update(max_input_bytes=4))
    limit = ax["config"]["runtime"]["hooks"]["max_input_bytes"]
    assert limit == 4
    with pytest.raises(ValueError, match="byte"):
        agy.strict_json(b'{"large":"receipt"}', limit, 64)


def test_tool_schema_override_controls_admitted_argument_shape(agy_world):
    w = agy_world
    schema = {
        "path_key": "OwnedPath",
        "command_key": None,
        "required": ["OwnedPath"],
        "optional": [],
        "types": {"OwnedPath": "path"},
        "stream_omitted_keys": [],
    }
    ax, _ = resolved(w, lambda cfg: cfg["runtime"]["tool_schemas"].__setitem__("read_file", schema))
    assert (
        guard.decide(
            {"toolCall": {"name": "read_file", "args": {"OwnedPath": str(w.cwd / "README.md")}}}, ax
        )["decision"]
        == "allow"
    )
    with pytest.raises(ValueError, match="key"):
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


def test_a_missing_owned_exit_settle_is_refused(agy_world):
    rt = copy.deepcopy(agy_world.cfg["runtime"])
    del rt["owned_exit_settle_milliseconds"]
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)


@pytest.mark.parametrize(
    "field,value",
    [
        ("env_allow", ["ANTHROPIC_BASE_URL"]),
        ("max_output_bytes", True),
        ("check_timeout_seconds", 0),
        ("owned_exit_settle_milliseconds", 0),
        ("owned_exit_settle_milliseconds", True),
        ("owned_exit_settle_milliseconds", "1000"),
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
