"""Agy worker CPU contracts; no real Agy, ACL, auth, provider or Git mutation."""

from __future__ import annotations

import copy
import hashlib
import json
import platform
import subprocess
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from agy_stream_double import (  # noqa: E402 - labelled stream/receipt double
    allowed_step,
    step_event,
    stream_text,
)

import agy_backend as agy  # noqa: E402 - select the staged tool module explicitly

SESSION = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def agy_world(tmp_path, monkeypatch):
    # Windows contract double on either test host; Linux production is unsupported.
    monkeypatch.setattr(agy, "RUNTIME_PLATFORM", "win32")
    monkeypatch.setattr(
        agy.module("native_authority"),
        "windows_roots",
        lambda: (tmp_path / "native-os", tmp_path / "native-programs"),
    )
    root = tmp_path / "root"
    cwd = root / ".tmp/worktrees/worker"
    cwd.mkdir(parents=True)
    (root / ".venv/Scripts").mkdir(parents=True)
    cfg = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))
    native = agy.module("native_authority")
    monkeypatch.setattr(native, "windows_host_sid", lambda: "S-1-5-21-1-2-3-1000")
    installation = tmp_path / "native-programs"
    installation.mkdir()
    executable = installation / "agy.exe"
    executable.write_bytes(b"inert trusted-installation fixture; never executed")
    monkeypatch.setattr(
        native, "protected_file", lambda path, **kw: None
    )  # OS metadata double only
    monkeypatch.setattr(
        native,
        "bootstrap_identity",
        lambda root, command, **kw: {"labelled_bootstrap_double": str(command)},
    )
    cfg["runtime"]["acl"].update(
        git_command="C:/Program Files/Git/cmd/git.exe",
        powershell_command="C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
        icacls_command="C:/Windows/System32/icacls.exe",
    )  # Labelled native-command schema fixtures; never executed.
    cfg["runtime"]["agy_command"] = str(executable)
    # Labelled build-list double: the inert fixture executable on this host's OS build.
    cfg["runtime"]["builds"] = [
        {
            "sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
            "os_version": platform.version(),
            "matcher": "*",
            "status": "probed",
            "sandbox": True,
        }
    ]
    # The committed residual names the real build's SHA; this double has its own build.
    cfg["runtime"]["profile_shell_residual"] = []
    cfg["runtime"]["platform"] = "win32"
    cfg["runtime"]["external_deny_paths"] = [
        str(tmp_path / "private-canary"),
        *(str(tmp_path / "profile" / name) for name in (".codex", ".claude", ".gemini", ".ssh")),
    ]
    # Synthetic adapter schemas only; never claimed as measured Agy arguments.
    cfg["runtime"]["tool_schemas"] = {
        "run_command": {
            "path_key": None,
            "command_key": "CommandLine",
            "required": ["CommandLine"],
            "optional": ["WaitMsBeforeAsync"],
            "types": {"CommandLine": "text", "WaitMsBeforeAsync": "foreground_wait"},
            "stream_omitted_keys": ["WaitMsBeforeAsync"],
        },
        "read_file": {
            "path_key": "AbsolutePath",
            "command_key": None,
            "required": ["AbsolutePath"],
            "optional": [],
            "types": {"AbsolutePath": "path"},
            "stream_omitted_keys": [],
        },
        "write_file": {
            "path_key": "TargetFile",
            "command_key": None,
            "required": ["TargetFile", "CodeContent"],
            "optional": [],
            "types": {"TargetFile": "path", "CodeContent": "text"},
            "stream_omitted_keys": [],
        },
        "edit_file": {
            "path_key": "TargetFile",
            "command_key": None,
            "required": ["TargetFile", "TargetContent", "ReplacementContent"],
            "optional": [],
            "types": {"TargetFile": "path", "TargetContent": "text", "ReplacementContent": "text"},
            "stream_omitted_keys": [],
        },
    }
    for role in cfg["roles"].values():
        role.update(model="test-model", effort="high")
    config = root / ".tmp/pm-state/agy.local.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps(cfg), encoding="utf8")
    guard_config = root / "tools/agent-workflow/guard_config.json"
    guard_config.parent.mkdir(parents=True)
    guard_config.write_bytes((TOOLS / "guard_config.json").read_bytes())
    cfg = agy.load_config(config, root=root)
    ax = agy.resolve_worker(cfg, "agy-dev", root, cwd, "worker", config, {})
    worker = {
        "backend": "agy",
        "agy": ax,
        "cwd": str(cwd),
        "model": "test-model",
        "effort": "high",
        "conversation_id": None,
        "session_id": SESSION,
        "turns": 0,
    }
    return SimpleNamespace(root=root, cwd=cwd, cfg=cfg, config=config, ax=ax, worker=worker)


def result(**kw):
    return json.dumps(
        {
            "status": "SUCCESS",
            "response": "done",
            "conversation_id": SESSION,
            "denied_actions": [],
            **kw,
        }
    ).encode()


def test_start_command_is_sandboxed_and_uses_profile(agy_world):
    w = agy_world
    command = agy.build_command(w.worker, w.root / "brief.md", False)
    assert command[0] == w.cfg["runtime"]["agy_command"]
    assert "--sandbox" in command and "--settings" in command
    assert command[command.index("--model") + 1] == "test-model"
    assert "--mode" in command and "--conversation" not in command


def test_resume_uses_only_recorded_conversation_and_refuses_mismatch(agy_world):
    w = agy_world
    with pytest.raises(ValueError, match="recorded conversation"):
        agy.build_command(w.worker, w.root / "brief.md", True)
    w.worker["conversation_id"] = SESSION
    assert agy.build_command(w.worker, w.root / "brief.md", True)[-2:] == [
        "--conversation",
        SESSION,
    ]
    with pytest.raises(ValueError, match="conversation"):
        agy.parse_log(
            result(conversation_id="22222222-2222-4222-8222-222222222222"), w.ax, 0, SESSION
        )


def test_success_status_with_empty_response_is_incomplete(agy_world):
    with pytest.raises(ValueError, match="incomplete"):
        agy.parse_log(result(response=" "), agy_world.ax, 0, None)


@pytest.mark.parametrize(
    "payload,rc",
    [
        (b'{"status":', 0),
        (result(denied_actions=[{"action": "read_file"}]), 0),
        (result(), 1),
        (result(status="PENDING"), 0),
        (result(denied_actions=None), 0),
    ],
)
def test_denied_actions_partial_json_or_nonzero_exit_never_succeed(agy_world, payload, rc):
    with pytest.raises(ValueError):
        agy.parse_log(payload, agy_world.ax, rc, None)


def test_cumulative_usage_gap_and_unknown_fields_are_truthful(agy_world):
    parsed = agy.parse_log(
        result(usage={"input_tokens": 120, "cache_read_tokens": 30, "output_tokens": 4}),
        agy_world.ax,
        0,
        None,
    )
    assert parsed["usage"] == {
        "input_tokens": 120,
        "cached_input_tokens": 30,
        "output_tokens": 4,
        "cache_write_input_tokens": None,
    }
    assert agy.parse_log(result(), agy_world.ax, 0, None)["usage"] is None
    delta, basis, folded = agy.module("codex_backend").attribute_usage(parsed["usage"], None, 2)
    assert delta == parsed["usage"] and basis == "aggregate" and folded == 2


def test_child_env_drops_credentials_and_anthropic_base_url(agy_world):
    env = agy.child_env(
        agy_world.worker,
        {
            "PATH": "owned",
            "ANTHROPIC_BASE_URL": "forbidden",
            "API_KEY": "dummy",
            "PYTHONPATH": "foreign",
        },
    )
    assert "ANTHROPIC_BASE_URL" not in env and "API_KEY" not in env
    assert env["PYTHONPATH"] == (agy_world.cwd / "src").as_posix()
    assert env["TEMP"] == agy_world.ax["scratch"]


def test_every_required_field_missing_invalid_or_placeholder_refuses(agy_world):
    rt = agy_world.cfg["runtime"]
    for key in rt:
        missing = dict(rt)
        missing.pop(key)
        with pytest.raises(ValueError):
            agy.validate_runtime(missing)
    for key in agy_world.ax["settings"]:
        missing = dict(agy_world.ax["settings"])
        missing.pop(key)
        with pytest.raises(ValueError):
            agy.validate_role(missing)
    with pytest.raises(ValueError, match="placeholder"):
        agy.load_config(TOOLS / "agy_profiles.json")


def test_every_operational_field_override_changes_observed_behavior(agy_world):
    w = agy_world
    ax = agy.resolve_worker(
        w.cfg,
        "agy-dev",
        w.root,
        w.cwd,
        "other",
        w.config,
        {"model": "different-model", "effort": "medium", "timeout_minutes": 300},
    )
    changed = {**w.worker, "agy": ax, "model": "different-model", "effort": "medium"}
    command = agy.build_command(changed, w.root / "brief.md", False)
    assert "different-model" in command and "medium" in command
    assert ax["settings"]["timeout_minutes"] == 300


def test_stored_profile_tamper_or_missing_keys_refuses(agy_world):
    for key in agy_world.ax:
        worker = copy.deepcopy(agy_world.worker)
        worker["agy"].pop(key)
        with pytest.raises(ValueError, match="retire and restart"):
            agy.require_worker(worker)
    worker = copy.deepcopy(agy_world.worker)
    worker["model"] = "tampered"
    with pytest.raises(ValueError, match="binding"):
        agy.require_worker(worker)


def test_version_or_qualification_mismatch_refuses_before_spawn(agy_world):
    calls = []
    with pytest.raises((ValueError, OSError)):
        agy.preflight(agy_world.worker, runner=lambda *a, **kw: calls.append(a))
    assert calls == []


@pytest.mark.parametrize(
    "path", ["../outside", "src/code.py", ".tmp/../escape", "tasks/../src/code.py"]
)
def test_link_escape_venv_overlap_and_protected_paths_refuse(agy_world, path):
    settings = dict(agy_world.ax["settings"], access="readonly", report_paths=[path])
    with pytest.raises(ValueError):
        agy.validate_role(settings)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_- ;\n", min_size=1, max_size=30))
def test_property_argv_cannot_disable_sandbox_or_select_implicit_resume(agy_world, model):
    w = agy_world
    try:
        ax = agy.resolve_worker(
            w.cfg, "agy-dev", w.root, w.cwd, "generated", w.config, {"model": model}
        )
    except ValueError:
        return
    worker = {**w.worker, "agy": ax, "model": model}
    argv = agy.build_command(worker, w.root / "brief.md", False)
    assert argv.count("--sandbox") == 1
    assert not set(argv) & {"--continue", "--last", "--dangerously-skip-permissions", "--add-dir"}
    assert argv[argv.index("--model") + 1] == model
    worker["conversation_id"] = SESSION
    assert agy.build_command(worker, w.root / "brief.md", True)[-2:] == ["--conversation", SESSION]


@pytest.fixture
def launcher(agy_world, monkeypatch):
    w = agy_world
    cw = agy.module("cli_worker")
    state = w.root / ".tmp/pm-state"
    monkeypatch.setattr(cw, "ROOT", w.root)
    monkeypatch.setattr(cw, "REGISTRY", state / "cli-workers.json")
    monkeypatch.setattr(cw, "LOCK", state / "cli-workers.lock")
    monkeypatch.setattr(cw, "JOBS", w.root / ".tmp/cli-jobs")
    monkeypatch.setattr(cw, "LEDGER", state / "ledger.jsonl")
    monkeypatch.setattr(
        cw, "BACKENDS", (*cw.BACKENDS, "agy") if "agy" not in cw.BACKENDS else cw.BACKENDS
    )
    monkeypatch.setattr(cw, "lint_gate", lambda *a: None)
    monkeypatch.setattr(
        cw,
        "guard_config",
        lambda: {
            "git_guard": {"worktrees_dir": ".tmp/worktrees"},
            "worker_runtime": {
                "project_busy_cap": 5,
                "hook_timeout_seconds": 30,
                "claude_projects": str(w.root / "transcripts"),
            },
        },
    )
    # Explicit labelled doubles: source/qualification/preflight and ACL are tested
    # separately; this fixture cannot run the real CLI or an ACL executable.
    w.events = []
    monkeypatch.setattr(agy, "preflight", lambda *a: w.events.append("preflight"))
    monkeypatch.setattr(
        agy, "qualification", lambda ax: agy.executable_identity(ax)
    )  # lifecycle double only
    acl_module = agy.module("worktree_acl")

    def pre_turn_check(*a, **kw):
        # Fix round 2: no flow may ever ask for the recursive post-turn reset (`after=True`).
        assert not kw.get("after"), "post-turn recursive ACL reset requested"
        w.events.append("acl-before")

    monkeypatch.setattr(acl_module, "check", pre_turn_check)
    monkeypatch.setattr(acl_module, "root_aces", lambda *a, **kw: ())  # labelled DACL-read double
    # The event name "acl-after" marks the post-turn ACL step (now the read-only `residue`), so every ordering
    # assertion about "the post-turn ACL step ran or was skipped" keeps its meaning.
    monkeypatch.setattr(
        acl_module,
        "residue",
        lambda *a, **kw: (
            w.events.append("acl-after")
            or {"added": [], "removed": [], "changed": [], "capability": [], "saved": None}
        ),
    )  # labelled post-turn inspection double: a clean worktree folder, nothing saved
    # Minimal git layout so the real tree snapshot can run: a linked worktree and the main .git internals.
    (w.root / ".git/worktrees/worker").mkdir(parents=True)
    (w.cwd / ".git").write_text(f"gitdir: {w.root / '.git/worktrees/worker'}", encoding="utf8")

    def prepare(worker):
        w.events.append("hooks")
        policy = w.root / ".tmp/pm-state/agy-hooks" / (uuid.uuid4().hex + ".json")
        policy.parent.mkdir(parents=True, exist_ok=True)
        policy.write_text("{}", encoding="utf8")
        hooks = agy.module("agy_hooks")  # the real session settings file the launch verifies
        hooks.write_settings(worker["agy"], hooks.settings_path(policy))
        policy.with_suffix(".receipts").mkdir(exist_ok=True)
        w.policy = policy
        return policy

    monkeypatch.setattr(agy.module("agy_hooks"), "prepare", prepare)
    w.real_launch = cw.launch_turn
    w.fake_jobs = []

    def contained(worker, directory, python, wrapper, identity):
        from test_owned_process_tree import Group

        layer = agy.module("owned_process_tree")
        group = Group(w.events)
        w.fake_jobs.append(group)
        return layer.OwnedTree(
            worker,
            directory,
            python,
            wrapper,
            identity,
            platform="win32",
            job_factory=lambda: group,
        )

    monkeypatch.setattr(agy.module("owned_process_tree"), "factory", contained)

    def launch(name, worker, command, env, log, timeout, **kwargs):
        assert "--sandbox" in command
        assert "ANTHROPIC_BASE_URL" not in env
        w.events.append("turn")
        receipts = w.policy.with_suffix(".receipts")
        args = {"AbsolutePath": str(w.cwd / "README.md")}
        step = allowed_step(receipts, 1, "read_file", args, install=w.policy.stem)
        log.write_text(
            stream_text(
                [step], usage={"input_tokens": 100, "cache_read_tokens": 20, "output_tokens": 5}
            ),
            encoding="utf8",
        )
        kwargs["stderr_file"].write_text("", encoding="utf8")
        worker["_owned_process_exit"] = True  # Explicit zero-members double, not native evidence.
        return 0

    monkeypatch.setattr(cw, "launch_turn", launch)
    w.message = w.root / "message.md"
    w.message.write_text("labelled offline task", encoding="utf8")
    w.cw = cw
    w.monkeypatch = monkeypatch

    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["cli_worker.py", *args])
        return cw.main()

    w.invoke = invoke
    w.start = [
        "start",
        "--backend",
        "agy",
        "--agy-config",
        str(w.config),
        "--profile",
        "agy-dev",
        "--name",
        "worker",
        "--cwd",
        str(w.cwd),
        "--message-file",
        str(w.message),
    ]
    return w


def test_settings_file_lives_through_the_turn_and_is_deleted_at_teardown(launcher):
    w = launcher
    seen = []
    inner = w.cw.launch_turn

    def watching(name, worker, cmd, *args, **kwargs):
        path = Path(cmd[cmd.index("--settings") + 1])
        seen.append(path.is_file())
        return inner(name, worker, cmd, *args, **kwargs)

    w.monkeypatch.setattr(w.cw, "launch_turn", watching)
    assert w.invoke(*w.start) == 0
    hooks = agy.module("agy_hooks")
    settings_file = hooks.settings_path(w.policy)
    assert seen == [True]  # present while the turn runs
    assert not settings_file.exists() and hooks.written_key(settings_file) not in hooks.WRITTEN
    assert w.policy.exists()  # the policy and receipts keep their own lifecycle


@pytest.mark.parametrize("retain_lease", [False, True])
def test_manage_task_list_is_labelled_and_non_list_turn_cannot_resume(
    launcher: SimpleNamespace, capsys: pytest.CaptureFixture[str], retain_lease: bool
) -> None:
    w = launcher
    tc = agy.module("agy_turn_check")
    build = w.cfg["runtime"]["builds"][0]
    sha = build["sha256"]
    w.monkeypatch.setattr(agy, "RESIDUAL_BUILD_SHA256", sha)
    label = "not_blockable_1.5.25"
    w.cfg["runtime"]["manage_task_residual"] = {"build_sha256": sha, "label": label}
    w.cfg["roles"]["agy-dev"]["allowed_tools"].append("manage_task")
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    w.monkeypatch.setattr(agy, "preflight", lambda *a: build)
    args = {"Action": "list"}
    launches = []

    def launch(
        name: str,
        worker: dict[str, Any],
        command: list[str],
        env: dict[str, str],
        log: Path,
        timeout: float,
        **kwargs: Any,
    ) -> int:
        launches.append(name)
        receipts = w.policy.with_suffix(".receipts")
        step = allowed_step(receipts, 1, "manage_task", args, install=w.policy.stem)
        log.write_text(stream_text([step]), encoding="utf8")
        kwargs["stderr_file"].write_text("", encoding="utf8")
        worker["_owned_process_exit"] = True
        return 0

    w.monkeypatch.setattr(w.cw, "launch_turn", launch)
    assert w.invoke(*w.start) == 0
    jobs = w.cw.JOBS / "worker"
    assert f"accepted residual: manage_task: {label}" in (jobs / "001.result.md").read_text("utf8")
    args["Action"] = "cancel"
    if retain_lease:
        w.monkeypatch.setattr(
            agy.module("worktree_acl"),
            "residue",
            lambda *a: {
                "added": ["labelled ACE"],
                "removed": [],
                "changed": [],
                "capability": [],
                "saved": None,
            },
        )
    send = ("send", "--name", "worker", "--message-file", str(w.message))
    assert w.cw.AGY_TASK_STOP_EXIT == 6
    assert w.invoke(*send) == 6
    assert tc.MANAGE_TASK_STOP in capsys.readouterr().err
    assert tc.MANAGE_TASK_STOP in (jobs / "002.result.md").read_text("utf8")
    entry = w.cw.load()["worker"]
    assert entry["status"] == "error manage_task_action"
    assert "agy_verified_turn" not in entry
    assert ("lease_retained" in entry) is retain_lease
    with pytest.raises(SystemExit) as refused:
        w.invoke(*send)
    assert refused.value.code == 6
    diagnostics = capsys.readouterr().err
    assert tc.MANAGE_TASK_STOP in diagnostics
    assert "agy turn unverified; retire this worker" in diagnostics
    assert launches == ["worker", "worker"]


def test_start_send_status_retire_and_notify_contract(launcher, capsys):
    w = launcher
    assert w.invoke(*w.start) == 0
    entry = w.cw.load()["worker"]
    assert entry["status"] == "idle" and entry["conversation_id"] == SESSION
    assert entry["agy_verified_turn"] == entry["turns"] == 1
    send = ("send", "--name", "worker", "--message-file", str(w.message))
    with pytest.raises(SystemExit) as refused:
        w.invoke(*send, "--timeout-minutes", "999")
    assert refused.value.code == 2
    assert "retains the qualified stored role" in capsys.readouterr().err
    assert w.cw.load()["worker"]["turns"] == 1
    assert w.invoke(*send) == 0
    entry = w.cw.load()["worker"]
    assert entry["agy_verified_turn"] == entry["turns"] == 2
    assert w.invoke("status", "--json") == 0
    capsys.readouterr()
    assert w.invoke("status") == 0
    assert "agy:test-model/high" in capsys.readouterr().out
    entry = w.cw.load()["worker"]
    entry["status"] = "busy"
    data = w.cw.load()
    data["worker"] = entry
    w.cw.save(data)
    with pytest.raises(SystemExit, match="mid-turn inbox"):
        w.cw.notify("worker", "offline message")
    entry["status"] = "idle"
    data["worker"] = entry
    w.cw.save(data)
    assert w.invoke("retire", "--name", "worker", "--purge-transcript") == 0
    assert w.cw.load()["worker"]["status"] == "retired"


def test_finish_gate_uses_native_exit_instead_of_success_summary(launcher):
    w = launcher
    write_success = w.cw.launch_turn

    def failed_native(*args, **kwargs):
        write_success(*args, **kwargs)
        return 23

    w.monkeypatch.setattr(w.cw, "launch_turn", failed_native)
    assert w.invoke(*w.start) == 1
    entry = w.cw.load()["worker"]
    assert entry["status"] == "error incomplete"
    assert entry["conversation_id"] is None
    assert "acl-after" in w.events


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        ("timeout", "error incomplete"),
        ("cancel", "error incomplete"),
        ("evidence", "error incomplete"),
        ("crash", "busy"),
    ],
)
@pytest.mark.parametrize("backend", ["agy", "codex", "claude"])
def test_resume_after_unverified_turn(
    launcher: SimpleNamespace, outcome: str, status: str, backend: str
) -> None:
    w = launcher
    cw = w.cw
    send = ("send", "--name", "worker", "--message-file", str(w.message))
    assert w.invoke(*w.start) == 0
    previous = cw.load()["worker"]
    assert previous["agy_verified_turn"] == 1

    if outcome == "crash":
        # A labelled abrupt loss after reservation: the driver never runs its finalizer.

        def crash(*args: object, **kwargs: object) -> None:
            raise KeyboardInterrupt()

        w.monkeypatch.setattr(cw, "run_turn", crash)
        with pytest.raises(KeyboardInterrupt):
            w.invoke(*send)
    elif outcome == "evidence":

        def fail_evidence(*args: object) -> None:
            raise MemoryError()

        w.monkeypatch.setattr(cw, "agy_turn_evidence", fail_evidence)
        assert w.invoke(*send) == 1
    else:

        def incomplete(*args: object, **kwargs: object) -> int:
            worker = args[1]
            assert isinstance(worker, dict)
            worker["_owned_process_exit"] = True  # No native process was created.
            if outcome == "timeout":
                return -9
            raise KeyboardInterrupt()

        w.monkeypatch.setattr(cw, "launch_turn", incomplete)
        if outcome == "timeout":
            assert w.invoke(*send) == 1
        else:
            with pytest.raises(KeyboardInterrupt):
                w.invoke(*send)

    entry = cw.load()["worker"]
    assert entry["status"] == status
    assert "agy_verified_turn" not in entry
    assert entry["conversation_id"] == previous["conversation_id"]

    def gone_or_absent(row: dict[str, object], role: str) -> tuple[object, str]:
        pid = row.get(f"{role}_pid")
        state: str = cw.GONE if pid else cw.NO_PID
        return pid, state

    # Model a dead launcher independently of the process running this test.
    w.monkeypatch.setattr(cw, "entry_process_state", gone_or_absent)
    if backend == "agy":
        w.events.clear()
        for _ in range(2):
            with pytest.raises(SystemExit, match="agy turn unverified; retire this worker"):
                w.invoke(*send)
        assert not w.events
        assert cw.load()["worker"] == entry
    else:
        entry["backend"] = backend
        entry.pop("agy")
        entry["codex"] = {"acl": w.cfg["runtime"]["acl"]}
        cw.save({"worker": entry})
        w.monkeypatch.setattr(cw, "turn_usage_settings", lambda *a: None)
        w.monkeypatch.setattr(cw.sibling("codex_backend"), "require_worker", lambda *a: None)
        resumed = []

        def finish(name: str, worker: dict[str, object], message: str, **kw: object) -> int:
            resumed.append((worker["backend"], kw["resume"]))
            return 0

        w.monkeypatch.setattr(cw, "run_turn", finish)
        assert w.invoke(*send) == 0
        assert resumed == [(backend, True)]


@pytest.mark.parametrize("stale_verdict", [None, True, 0, "1", 2])
def test_idle_agy_without_current_verdict_is_refused(
    launcher: SimpleNamespace, stale_verdict: object
) -> None:
    w = launcher
    assert w.invoke(*w.start) == 0
    data = w.cw.load()
    if stale_verdict is None:
        del data["worker"]["agy_verified_turn"]
    else:
        data["worker"]["agy_verified_turn"] = stale_verdict
    w.cw.save(data)
    w.events.clear()
    with pytest.raises(SystemExit, match="agy turn unverified; retire this worker"):
        w.invoke("send", "--name", "worker", "--message-file", str(w.message))
    assert w.events == []


def test_resume_checks_current_row_after_preflight(launcher: SimpleNamespace) -> None:
    w = launcher
    assert w.invoke(*w.start) == 0

    def lose_verdict(*args: object) -> None:
        data = w.cw.load()
        data["worker"]["status"] = "error incomplete"
        w.cw.save(data)

    w.monkeypatch.setattr(agy, "preflight", lose_verdict)
    w.events.clear()
    with pytest.raises(SystemExit, match="agy turn unverified; retire this worker"):
        w.invoke("send", "--name", "worker", "--message-file", str(w.message))
    assert w.events == []
    assert w.cw.load()["worker"]["status"] == "error incomplete"


@pytest.mark.parametrize("outcome", ["success", "error", "timeout", "cancel"])
def test_acl_order_start_resume_success_error_timeout_cancel(launcher, outcome):
    w = launcher
    if outcome != "success":

        def bad(*args, **kwargs):
            w.events.append("turn")
            args[1]["_owned_process_exit"] = True  # This labelled double never creates a process.
            if outcome == "cancel":
                raise KeyboardInterrupt()
            if outcome == "timeout":
                raise subprocess.TimeoutExpired("fake", 1)
            raise OSError("labelled failure")

        w.monkeypatch.setattr(w.cw, "launch_turn", bad)
    if outcome == "cancel":
        with pytest.raises(KeyboardInterrupt):
            w.invoke(*w.start)
    else:
        assert w.invoke(*w.start) == (0 if outcome == "success" else 1)
    flow = ["preflight", "preflight", "acl-before", "hooks", "turn", "acl-after"]
    assert (
        w.events == flow
    )  # "acl-after" is the read-only inspection; a reset would fail the fixture
    assert w.cw.load()["worker"]["status"] != "busy"
    if outcome == "success":
        w.events.clear()
        assert w.invoke("send", "--name", "worker", "--message-file", str(w.message)) == 0
        assert w.events == flow


def test_post_acl_inspection_failure_overrides_model_success_and_keeps_the_lease(launcher):
    w = launcher

    def failed(*args, **kwargs):
        raise ValueError("postcheck failed")

    w.monkeypatch.setattr(agy.module("worktree_acl"), "residue", failed)
    assert w.invoke(*w.start) == 1
    assert w.cw.load()["worker"]["status"] == "error incomplete"
    rows = [json.loads(x) for x in w.cw.LEDGER.read_text("utf8").splitlines()]
    assert "post-turn ACL inspection failed" in rows[-1]["result"]
    assert list((w.root / ".tmp/pm-state/worktree-turns").glob("*")), (
        "an unverified ACL step keeps the lease"
    )


def jump_clock(w):
    """Labelled clock double: every reading is 1000 s later, so the poll loop reaches its deadline at once."""
    proxy = SimpleNamespace(**{k: getattr(time, k) for k in dir(time) if not k.startswith("_")})
    ticks = iter(range(0, 10**9, 1000))
    proxy.monotonic = lambda: next(ticks)
    w.monkeypatch.setattr(w.cw, "time", proxy)


def test_background_or_timeout_stops_owned_tree_and_records_failure(launcher):
    w = launcher
    from test_owned_process_tree import Gate

    class Process:
        pid = 67891
        waits = 0
        returncode = None
        stdin = Gate(w.events)

        def wait(self, timeout):
            self.waits += 1
            assert timeout > 0
            if not w.fake_jobs[0].terminated:
                # The worker keeps running until the host stops its owned tree.
                raise w.cw.subprocess.TimeoutExpired("agy", timeout)
            self.returncode = -9
            return -9

    jump_clock(w)
    w.monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    w.monkeypatch.setattr(w.cw.subprocess, "Popen", lambda *args, **kwargs: Process())
    w.monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    w.monkeypatch.setattr(w.cw, "entry_process_state", lambda *a: (67891, w.cw.GONE))
    assert w.invoke(*w.start) == 1
    assert w.fake_jobs[0].terminated is True
    assert w.cw.load()["worker"]["status"] == "error incomplete"


def test_registry_replacement_is_not_overwritten(launcher):
    w = launcher
    original = w.cw.launch_turn

    def replace(*args, **kwargs):
        rc = original(*args, **kwargs)
        data = w.cw.load()
        data["worker"]["session_id"] = "replacement"
        data["worker"]["status"] = "idle"
        w.cw.save(data)
        return rc

    w.monkeypatch.setattr(w.cw, "launch_turn", replace)
    assert w.invoke(*w.start) == 1
    assert w.cw.load()["worker"]["session_id"] == "replacement"


def test_cleanup_never_follows_links_or_deletes_unowned_paths(agy_world):
    w = agy_world
    scratch = agy.prepare_scratch(w.worker)
    (scratch / ".agy-owner").write_text("different-owner", encoding="utf8")
    with pytest.raises(ValueError, match="owner"):
        agy.clean_scratch(w.worker)
    assert scratch.exists()
    (scratch / ".agy-owner").write_text(SESSION, encoding="utf8")
    agy.clean_scratch(w.worker)
    assert not scratch.exists()


def test_legacy_snapshot_flow_files_unchanged():
    # Legacy launch/workspace wrappers are unchanged; review parameters are tested by their contract.
    identities = {
        "gemini-ws.ps1": "2b05c5db7874b6dc75c9cd6f525cd2f638783e5b083e91205d7f8c89a4f4b01f",
    }
    for name, expected in identities.items():
        assert (
            hashlib.sha256((TOOLS / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            == expected
        )


def test_failed_native_tree_kill_is_not_reported_as_success(monkeypatch):
    cw = agy.module("cli_worker")
    monkeypatch.setattr(cw, "process_state", lambda *a: cw.ALIVE)
    monkeypatch.setattr(cw.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    native = cw.sibling("native_authority")
    monkeypatch.setattr(native, "resolve", lambda root, command, **kw: Path(command))
    monkeypatch.setattr(native, "windows_roots", lambda: (Path("C:/Windows"),))
    if sys.platform == "win32":
        assert cw.kill_tree(12345, 123.0) is False


def test_untrusted_native_tree_kill_refuses_without_execution(monkeypatch):
    cw = agy.module("cli_worker")
    monkeypatch.setattr(cw, "process_state", lambda *a: cw.ALIVE)
    native = cw.sibling("native_authority")

    def refuse(*a, **k):
        raise ValueError("untrusted native authority double")

    monkeypatch.setattr(native, "resolve", refuse)
    monkeypatch.setattr(
        cw.subprocess, "run", lambda *a, **k: pytest.fail("untrusted native tool executed")
    )
    if sys.platform == "win32":
        assert cw.kill_tree(12345, 123.0) is False


def test_launcher_forwards_the_missing_read_cap_and_the_verified_build(launcher):
    # agyfix3: the missing-read class is active only when the launcher passes the role cap and the build identity.
    w = launcher
    tc = w.cw.sibling("agy_turn_check")
    seen = []
    real = tc.verify_turn

    def spy(*args, **kwargs):
        seen.append(kwargs)
        return real(*args, **kwargs)

    w.monkeypatch.setattr(tc, "verify_turn", spy)
    role = json.loads(w.config.read_text(encoding="utf-8"))["roles"]["agy-dev"]
    admitted = "ab" * 32
    # Labelled double: preflight admits one build row; the launcher must bind exactly that row's identity.
    w.monkeypatch.setattr(
        agy, "preflight", lambda *a: w.events.append("preflight") or {"sha256": admitted}
    )
    assert w.invoke(*w.start) == 0
    assert len(seen) == 1
    assert seen[0]["caps"]["max_missing_reads"] == role["max_missing_reads"]
    assert seen[0]["caps"]["max_tool_errors"] == role["max_tool_errors"]
    assert seen[0]["build_sha256"] == admitted


def test_launcher_without_an_admitted_build_row_takes_the_strict_path(launcher):
    w = launcher  # the fixture's preflight double returns no build row
    tc = w.cw.sibling("agy_turn_check")
    seen = []
    real = tc.verify_turn
    w.monkeypatch.setattr(tc, "verify_turn", lambda *a, **kw: seen.append(kw) or real(*a, **kw))
    assert w.invoke(*w.start) == 0
    assert seen[0]["build_sha256"] is None


def test_launcher_writes_the_evidence_traceback_sidecar(launcher):
    w = launcher

    def broken(*a, **kw):
        raise MemoryError()

    w.monkeypatch.setattr(w.cw, "agy_turn_evidence", broken)
    assert w.invoke(*w.start) != 0
    jobs = w.root / ".tmp/cli-jobs/worker"
    head = (jobs / "001.result.md").read_text(encoding="utf-8")
    assert "evidence collection failed: MemoryError" in head
    assert "traceback in 001.evidence.error.txt" in head
    assert "broken" in (jobs / "001.evidence.error.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("role", ["agy-dev", "agy-review"])
@pytest.mark.parametrize("tool", ["find_by_name", "read_file"])
@pytest.mark.parametrize("state", ["DONE", "ERROR"])
def test_unreceipted_tool_turn_discards_the_response(launcher, role, tool, state):
    w = launcher
    rejected_response = "labelled model response to discard"
    build = w.cfg["runtime"]["builds"][0]["sha256"]
    w.cfg["runtime"]["a1_unreceipted_residual"] = {"build_sha256": build, "decision": "888"}
    w.monkeypatch.setattr(agy, "MEASURED_RESIDUAL_BUILD_SHA256", build)
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    normal_launch = w.cw.launch_turn

    def launch(name, worker, command, env, log, timeout, **kwargs):
        rc = normal_launch(name, worker, command, env, log, timeout, **kwargs)
        events = [json.loads(line) for line in log.read_text("utf8").splitlines()]
        events[-1]["result"]["response"] = rejected_response
        events.insert(
            -1, step_event(27, tool, {"AbsolutePath": str(w.cwd / "README.md")}, state=state)
        )
        log.write_text("\n".join(map(json.dumps, events)) + "\n", encoding="utf8")
        return rc

    w.monkeypatch.setattr(w.cw, "launch_turn", launch)
    assert w.invoke(*(role if arg == "agy-dev" else arg for arg in w.start)) != 0
    result = (w.root / ".tmp/cli-jobs/worker/001.result.md").read_text("utf8")
    assert result.startswith("INCOMPLETE:")
    assert "tool step 27 has no guard receipt" in result
    assert rejected_response not in result
    assert w.cw.load()["worker"]["status"] == "error incomplete"


def test_launcher_writes_the_traceback_of_an_argumentless_driver_exception(launcher):
    w = launcher

    def broken(*a, **kw):
        raise MemoryError()

    w.monkeypatch.setattr(w.cw, "launch_turn", broken)
    assert w.invoke(*w.start) != 0
    jobs = w.root / ".tmp/cli-jobs/worker"
    head = (jobs / "001.result.md").read_text(encoding="utf-8")
    assert "MemoryError" in head and "traceback in 001.error.txt" in head
    text = (jobs / "001.error.txt").read_text(encoding="utf-8")
    assert "MemoryError" in text and "broken" in text  # the raising frame survives


def _raised(exc):
    try:
        raise exc
    except BaseException as caught:
        return caught


def test_driver_traceback_keeps_the_cause_chain(tmp_path):
    cw = agy.module("cli_worker")
    try:
        try:
            raise OSError("inner cause")
        except OSError as inner:
            raise MemoryError() from inner
    except MemoryError as exc:
        note = cw.write_driver_traceback(tmp_path / "e.txt", exc, 65536)
    text = (tmp_path / "e.txt").read_text(encoding="utf-8")
    assert note == "traceback in e.txt"
    assert "inner cause" in text and "direct cause" in text and "MemoryError" in text


@pytest.mark.parametrize("cap", [1, 10, 200, 4096])
def test_driver_traceback_never_exceeds_the_configured_cap(tmp_path, cap):
    cw = agy.module("cli_worker")
    exc = _raised(ValueError("x" * 20000 + " tail-message é"))
    cw.write_driver_traceback(tmp_path / "e.txt", exc, cap)
    data = (tmp_path / "e.txt").read_bytes()
    assert 0 < len(data) <= cap
    if cap > len(cw.TRACEBACK_CUT_MARKER) + 40:
        assert cw.TRACEBACK_CUT_MARKER in data and data.startswith(b"Traceback")
        assert data.rstrip().endswith("tail-message é".encode())


@pytest.mark.parametrize("cap", range(1, 90))
def test_driver_traceback_cut_inside_a_code_point_stays_utf8(tmp_path, cap):
    cw = agy.module("cli_worker")
    exc = _raised(ValueError("\U0001f642" * 40 + "é" * 40))
    cw.write_driver_traceback(tmp_path / "e.txt", exc, cap)
    data = (tmp_path / "e.txt").read_bytes()
    assert len(data) <= cap
    data.decode("utf-8")  # strict: no partial sequence at either cut


def test_driver_traceback_below_the_cap_is_written_whole(tmp_path):
    cw = agy.module("cli_worker")
    cw.write_driver_traceback(tmp_path / "e.txt", _raised(KeyError("k")), 65536)
    data = (tmp_path / "e.txt").read_bytes()
    assert cw.TRACEBACK_CUT_MARKER not in data and b"KeyError" in data


def test_driver_traceback_write_failure_is_reported_never_raised(tmp_path):
    cw = agy.module("cli_worker")
    note = cw.write_driver_traceback(tmp_path / "no-dir" / "e.txt", _raised(MemoryError()), 100)
    assert note.startswith("traceback not written: ")


def test_native_tree_kill_uses_configured_command_deadline_and_state(monkeypatch):
    cw = agy.module("cli_worker")
    calls = []
    cfg = {
        "native_taskkill": {"command": "D:/ProtectedOS/custom-taskkill.exe", "timeout_seconds": 17},
        "native_state_dir": "tools/agent-workflow/.tmp/kill-unit",
    }
    monkeypatch.setattr(cw, "guard_config", lambda: cfg)
    monkeypatch.setattr(cw, "process_state", lambda *a: cw.ALIVE)
    monkeypatch.setattr(
        cw.sibling("native_authority"),
        "run",
        lambda *a, **k: calls.append((a, k)) or SimpleNamespace(returncode=0),
    )
    if sys.platform == "win32":
        assert cw.kill_tree(12345, 123.0)
        args, kw = calls[0]
        assert args[:3] == (
            cw.ROOT,
            [cfg["native_taskkill"]["command"], "/T", "/F", "/PID", "12345"],
            17,
        )
        assert kw["state_dir"] == cfg["native_state_dir"]


def test_shared_codex_launch_binds_absolute_executable_and_session_cwd(tmp_path, monkeypatch):
    cw = agy.module("cli_worker")
    # This path/cwd-only double uses the unchanged POSIX runner; Windows job
    # ordering and stop failures have their own full controller doubles.
    monkeypatch.setattr(cw, "NATIVE_WINDOWS", False)
    calls = []
    worker = {"backend": "codex", "cwd": str(tmp_path / "worker"), "session_id": "unit-session"}
    native = cw.sibling("native_authority")
    monkeypatch.setattr(
        native, "resolve", lambda root, command, **kw: Path(command)
    )  # installation double
    worker["codex"] = {
        "command": [sys.executable],
        "acl": {"trusted_extra_principals": [], "worker_principals": []},
        "project_root": str(tmp_path),
        "executable": native.file_identity(Path(sys.executable)),
    }
    monkeypatch.setattr(
        cw.subprocess,
        "Popen",
        lambda command, **kw: (
            calls.append((command, kw)) or SimpleNamespace(pid=12345, wait=lambda **k: 0)
        ),
    )
    monkeypatch.setattr(cw, "own_start", lambda pid: 123.0)
    monkeypatch.setattr(cw, "update_entry", lambda *a: True)
    command = [sys.executable, "-C", worker["cwd"]]
    assert cw.launch_turn("unit", worker, command, {}, tmp_path / "unit.log", 1) == 0
    assert calls[0][1]["cwd"] == worker["cwd"]
    with pytest.raises(ValueError, match="qualified executable"):
        cw.launch_turn("unit", worker, ["codex.exe"], {}, tmp_path / "refused.log", 1)
    assert len(calls) == 1


def test_unreaped_worker_keeps_identity_and_refuses_acl_reset(launcher):
    w = launcher

    def unreaped(name, worker, *args, **kwargs):
        worker["_owned_process_exit"] = False
        w.cw.update_entry(
            name, worker["session_id"], {"worker_pid": 67891, "worker_created": 123.0}
        )
        raise subprocess.TimeoutExpired("labelled-unreaped-worker", 1)

    w.monkeypatch.setattr(w.cw, "launch_turn", unreaped)
    assert w.invoke(*w.start) == 1
    entry = w.cw.load()["worker"]
    assert entry["worker_pid"] == 67891
    assert "acl-after" not in w.events
    assert Path(entry["agy"]["scratch"]).exists()
    # No native process was created; restore the labelled fixture's owned scratch.
    agy.clean_scratch(entry)


def test_shutdown_timeout_override_reaches_owned_wait(launcher):
    w = launcher
    w.cfg["runtime"]["shutdown_timeout_seconds"] = 23
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    waits = []
    from test_owned_process_tree import Gate

    class Process:
        pid = 67891
        returncode = None
        stdin = Gate(w.events)

        def wait(self, timeout):
            waits.append(timeout)
            self.returncode = -9
            return -9

    jump_clock(w)
    w.monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    w.monkeypatch.setattr(w.cw.subprocess, "Popen", lambda *a, **kw: Process())
    w.monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    assert w.invoke(*w.start) == 1
    # The deadline is reached by the poll loop itself, so only the shutdown wait reaches the process.
    assert waits and all(0 < t <= 23 for t in waits)
