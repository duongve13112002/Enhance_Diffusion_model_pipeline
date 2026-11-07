"""Codex backend of cli_worker.py (decision 596) against tests/fake_codex.py, a TEST DOUBLE.

Nothing here runs real Codex: the fake records its arguments, stdin and environment and prints scripted `--json`
events, so these tests prove how the launcher builds, supervises and records a turn, not how Codex behaves.
"""

# The refusal table reads best as `RUNTIME + ["field"]` paths, so the list-concatenation rule is off in this file.
# ruff: noqa: RUF005
from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import make_link

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
FAKE = HERE / "fake_codex.py"
spec = importlib.util.spec_from_file_location("cli_worker", TOOLS / "cli_worker.py")
assert spec is not None and spec.loader is not None
cw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cw)
cb = cw.sibling("codex_backend")
us = cw.sibling("usage_snapshot")

THREAD_A = "11111111-1111-4111-8111-111111111111"
THREAD_B = "22222222-2222-4222-8222-222222222222"
BRIEF = "[brief] do the work; the words error and failed are only text"
USAGE_1 = {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 50}
USAGE_2 = {"input_tokens": 3000, "cached_input_tokens": 200, "output_tokens": 120}
USAGE_3 = {"input_tokens": 6000, "cached_input_tokens": 2900, "output_tokens": 300}


class World:
    """A project root with a worktree-like cwd, a Codex home OUTSIDE the root, a config and a fake plan."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tmp = tmp_path
        self.root = tmp_path / "root"
        self.cwd = self.root / "wt"
        self.home = tmp_path / "codex-home"
        self.record = tmp_path / "record"
        self.state = self.root / ".tmp" / "pm-state"
        for checkout in (self.root, self.cwd):
            (checkout / ".secrets").mkdir(parents=True)
            (checkout / ".secrets" / "README.md").write_text("tracked readme", encoding="utf-8")
        (self.root / ".venv" / "Lib" / "site-packages").mkdir(parents=True)
        (self.root / ".venv" / "lib" / "python3.12" / "site-packages").mkdir(parents=True)
        self.python_dir = self.root / ".tmp" / "codex-python"
        (self.python_dir / "bin").mkdir(parents=True)
        (self.python_dir / "python.exe").write_text("", encoding="utf-8")
        (self.python_dir / "bin" / "python").write_text("", encoding="utf-8")
        self.msg = tmp_path / "brief.md"
        self.msg.write_text(BRIEF, encoding="utf-8")
        self.config = tmp_path / "codex_profiles.json"
        self.plan_file = tmp_path / "plan.json"
        self.write_config()
        self.plan()
        monkeypatch.setattr(cw, "ROOT", self.root)
        monkeypatch.setattr(cw, "REGISTRY", self.state / "cli-workers.json")
        monkeypatch.setattr(cw, "LOCK", self.state / "cli-workers.lock")
        monkeypatch.setattr(cw, "JOBS", self.root / ".tmp" / "cli-jobs")
        monkeypatch.setattr(cw, "LEDGER", self.state / "worker-ledger.jsonl")
        monkeypatch.setattr(cw, "lint_gate", lambda *args, **kwargs: None)
        monkeypatch.setenv("FAKE_CODEX_PLAN", str(self.plan_file))
        for name, value in {
            "ANTHROPIC_API_KEY": "ambient-anthropic",
            "ANTHROPIC_BASE_URL": "https://example.invalid",
            "OPENAI_API_KEY": "ambient-openai",
            "GITHUB_TOKEN": "ambient-token",
            "SOME_SECRET": "ambient-secret",
            "FAKE_ALLOWED": "allowed-value",
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("CODEX_HOME", raising=False)
        self.monkeypatch = monkeypatch

    def config_dict(self) -> dict[str, Any]:
        return {
            "runtime": {
                "codex_command": [sys.executable, "-B", str(FAKE)],
                "codex_home": str(self.home),
                "windows_sandbox": "elevated",
                "permission_profile": "project-worker",
                "extra_deny_paths": [],
                "scratch_dir": ".tmp/codex-run",
                "python_dir": ".tmp/codex-python",
                "check_timeout_seconds": 20,
                "env_allow": ["FAKE_CODEX_PLAN", "FAKE_ALLOWED"],
            },
            "roles": {
                "codex-dev": {
                    "model": "test-model",
                    "effort": "high",
                    "web_search": "disabled",
                    "timeout_minutes": 30,
                },
            },
            "usage": {"stale_minutes": 60, "cache_warn_ratio": 0.5},
        }

    def write_config(self, mutate: Any = None) -> dict[str, Any]:
        cfg = self.config_dict()
        if mutate is not None:
            mutate(cfg)
        self.config.write_text(json.dumps(cfg), encoding="utf-8")
        return cfg

    def plan(self, **kwargs: Any) -> None:
        body = {
            "record": str(self.record),
            "turns": [{"thread_id": THREAD_A, "usage": USAGE_1}],
            **kwargs,
        }
        self.plan_file.write_text(json.dumps(body), encoding="utf-8")

    def run(self, *args: str) -> int:
        self.monkeypatch.setattr("sys.argv", ["cli_worker.py", *args])
        return cw.main()

    def start(self, name: str = "w1", *extra: str) -> int:
        return self.run(
            "start", "--backend", "codex", "--name", name, "--profile", "codex-dev", "--cwd", str(self.cwd),
            "--message-file", str(self.msg), "--codex-config", str(self.config), "--label", "T-TEST", *extra,
        )  # fmt: skip

    def send(self, name: str = "w1", *extra: str) -> int:
        return self.run("send", "--name", name, "--message-file", str(self.msg), *extra)

    def entry(self, name: str = "w1") -> dict[str, Any]:
        return json.loads(cw.REGISTRY.read_text(encoding="utf-8"))[name]

    def calls(self) -> list[dict[str, Any]]:
        files = sorted(self.record.glob("[0-9]*.json"), key=lambda p: int(p.stem))
        return [json.loads(p.read_text(encoding="utf-8")) for p in files]

    def execs(self) -> list[dict[str, Any]]:
        return [c for c in self.calls() if c["argv"][0] == "exec"]

    def sandboxes(self) -> list[dict[str, Any]]:
        return [c for c in self.calls() if c["argv"][0] == "sandbox"]

    def ledger(self) -> list[dict[str, Any]]:
        return [json.loads(x) for x in cw.LEDGER.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


def worker_dict(world: World, thread: str | None = THREAD_A, **codex: Any) -> dict[str, Any]:
    cfg = cb.load_codex_config(world.config)
    cx, model, effort = cb.resolve_worker(
        cfg, "codex-dev", world.root, world.cwd, "w1", world.config, os.environ
    )
    return {
        "backend": "codex", "model": model, "effort": effort, "cwd": str(world.cwd), "thread_id": thread,
        "codex": {**cx, **codex},
    }  # fmt: skip


# ---- command line (items 1, 4, 6, 12, 13) ---------------------------------------------------------------------


def test_an_unknown_role_is_refused_before_anything_is_registered(world: World) -> None:
    cfg = cb.load_codex_config(world.config)
    with pytest.raises(SystemExit, match="unknown codex role"):
        cb.resolve_worker(
            cfg, "no-such-role", world.root, world.cwd, "w1", world.config, os.environ
        )
    with pytest.raises(SystemExit):
        world.run(
            "start", "--backend", "codex", "--name", "w1", "--profile", "no-such-role",
            "--cwd", str(world.cwd), "--message-file", str(world.msg), "--codex-config", str(world.config),
        )  # fmt: skip
    assert not cw.REGISTRY.exists() and not world.calls()


def test_start_command_shape_prompt_on_stdin_and_inline_permissions(world: World) -> None:
    assert world.start() == 0
    (call,) = world.execs()
    argv = call["argv"]
    assert argv[:4] == ["exec", "-C", str(world.cwd), "--json"]
    assert argv[4:6] == ["-m", "test-model"]
    assert argv[-1] == "-" and argv[-3] == "-o"
    assert call["stdin"] == BRIEF and BRIEF not in " ".join(argv)
    overrides = [argv[i + 1] for i, item in enumerate(argv) if item == "-c"]
    assert 'default_permissions="project-worker"' in overrides
    assert 'permissions.project-worker.extends=":workspace"' in overrides
    assert 'windows.sandbox="elevated"' in overrides
    assert 'model_reasoning_effort="high"' in overrides and 'web_search="disabled"' in overrides
    table = next(o for o in overrides if o.startswith("permissions.project-worker.filesystem="))
    assert '":workspace_roots"={".secrets"="deny"}' in table
    for path in (world.home / "auth.json", world.root / ".secrets", world.cwd / ".secrets"):
        assert cb.toml_string(str(path)) + '="deny"' in table
    assert not {"-s", "--sandbox", "--last", "--add-dir"} & set(argv)
    assert call["cwd"] == str(world.cwd)


def test_resume_uses_the_captured_thread_and_none_of_the_forbidden_flags(world: World) -> None:
    world.plan(
        turns=[{"thread_id": THREAD_A, "usage": USAGE_1}, {"thread_id": THREAD_B, "usage": USAGE_2}]
    )
    assert world.start() == 0
    assert world.entry()["thread_id"] == THREAD_A != world.entry()["session_id"]
    assert world.send() == 0
    _first, second = world.execs()
    argv = second["argv"]
    assert argv[:3] == ["exec", "resume", "--json"]
    assert argv[-2:] == [THREAD_A, "-"] and second["stdin"] == BRIEF
    assert not {"--last", "-C", "-s", "--sandbox", "--add-dir"} & set(argv)
    assert second["cwd"] == str(world.cwd)
    assert world.entry()["thread_id"] == THREAD_A  # a later stream never rebinds the worker
    assert "default_permissions" in " ".join(argv) and 'windows.sandbox="elevated"' in " ".join(
        argv
    )


def test_missing_thread_id_is_an_error_and_not_resumable(world: World) -> None:
    world.plan(turns=[{"mode": "no_thread", "usage": USAGE_1}])
    assert world.start() == 1
    entry = world.entry()
    assert entry["thread_id"] is None and entry["status"].startswith("error")
    assert "no thread id" in world.ledger()[0]["result"]
    with pytest.raises(SystemExit, match="no Codex thread id"):
        world.send()
    assert len(world.execs()) == 1


def test_a_retired_name_restarted_gets_a_fresh_binding(world: World) -> None:
    assert world.start() == 0
    first = world.entry()
    assert world.run("retire", "--name", "w1") == 0
    world.plan(turns=[{"thread_id": THREAD_B, "usage": USAGE_1}])
    assert world.start() == 0
    second = world.entry()
    assert second["session_id"] != first["session_id"]
    assert (first["thread_id"], second["thread_id"]) == (THREAD_A, THREAD_B)


def test_non_default_overrides_reach_the_command_and_the_registry(world: World) -> None:
    assert (
        world.start("w1", "--model", "other-model", "--effort", "low", "--timeout-minutes", "7")
        == 0
    )
    argv = world.execs()[0]["argv"]
    assert argv[argv.index("-m") + 1] == "other-model"
    assert 'model_reasoning_effort="low"' in argv
    assert world.entry()["timeout_minutes"] == 7 and world.entry()["effort"] == "low"
    world.plan(turns=[{"thread_id": THREAD_A, "usage": USAGE_1}])
    assert world.send("w1", "--effort", "xhigh") == 0
    assert 'model_reasoning_effort="xhigh"' in world.execs()[-1]["argv"]


@pytest.mark.parametrize(
    "flags",
    [
        ("--cache-ttl", "5m"),
        ("--ctx-nudge", "100"),
        ("--autocompact-window", "200000"),
        ("--mcp", "minimal"),
        ("--advisor", "opus"),
        ("--git-guard", "merge"),
        ("--effort", "ultra"),
    ],
)
def test_start_refuses_flags_a_codex_worker_cannot_honour(
    world: World, flags: tuple[str, ...]
) -> None:
    with pytest.raises(SystemExit):
        world.start("w1", *flags)
    assert not cw.REGISTRY.exists() and not world.record.exists()


def test_start_refuses_an_effort_ultra_from_a_send_and_a_placeholder_model(world: World) -> None:
    assert world.start() == 0
    with pytest.raises(SystemExit):  # argparse: ultra is not an accepted --effort choice
        world.send("w1", "--effort", "ultra")
    with pytest.raises(SystemExit, match="ultra"):
        cb.validate_effort("--effort", "ultra")
    with pytest.raises(SystemExit, match="placeholder"):
        world.start("w2", "--model", "<codex model id>")


def test_notify_is_refused_for_a_codex_worker(world: World) -> None:
    assert world.start() == 0
    data = json.loads(cw.REGISTRY.read_text(encoding="utf-8"))
    data["w1"]["status"] = "busy"
    cw.REGISTRY.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit, match="Codex has no PostToolUse hook"):
        cw.notify("w1", "hello")


@pytest.mark.parametrize(
    "arg",
    [
        "-s",
        "--sandbox",
        "--sandbox=read-only",
        "--dangerously-bypass-approvals-and-sandbox",
        "--dangerously-bypass-hook-trust",
        'sandbox_mode="danger-full-access"',
        "default_permissions=:danger-full-access",
        'service_tier="fast"',
        'model_reasoning_effort="ultra"',
    ],
)
def test_unsafe_arguments_are_refused_at_the_last_gate(arg: str) -> None:
    with pytest.raises(SystemExit, match="refused argument"):
        cb.refuse_unsafe_args(["exec", "-c", arg])


def test_build_command_never_emits_a_refused_argument(world: World, tmp_path: Path) -> None:
    for resume in (False, True):
        cmd = cb.build_command(worker_dict(world), resume, tmp_path / "r.md")
        cb.refuse_unsafe_args(cmd[3:])
        assert "--last" not in cmd and "-s" not in cmd and "--sandbox" not in cmd


# ---- config validation (items 1, 10, 14; configuration audit refusal rows) ------------------------------------


def drop(path: list[str]) -> Any:
    def apply(cfg: dict[str, Any]) -> None:
        node = cfg
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]

    return apply


def put(path: list[str], value: Any) -> Any:
    def apply(cfg: dict[str, Any]) -> None:
        node = cfg
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


RUNTIME = ["runtime"]
ROLE = ["roles", "codex-dev"]
REFUSALS = [
    *[(drop(RUNTIME + [k]), "missing field") for k in cb.RUNTIME_KEYS],
    *[(drop(ROLE + [k]), "missing field") for k in cb.ROLE_KEYS],
    (drop(["usage"]), "expected exactly the keys"),
    (drop(["usage", "stale_minutes"]), "missing field"),
    (drop(["usage", "cache_warn_ratio"]), "missing field"),
    (put(ROLE + ["model"], "<codex model id>"), "placeholder"),
    (put(ROLE + ["model"], ""), "non-empty"),
    (put(ROLE + ["model"], "two words"), "white-space"),
    (put(ROLE + ["effort"], "ultra"), "refused"),
    (put(ROLE + ["effort"], "Fast Mode"), "refused|white-space"),
    (put(ROLE + ["effort"], 3), "non-empty string"),
    (put(ROLE + ["service_tier"], "fast"), "fast service tier"),
    (put(ROLE + ["sandbox_mode"], "danger-full-access"), "sandbox_mode"),
    (put(ROLE + ["dangerously_bypass"], True), "refused"),
    (put(ROLE + ["surprise"], 1), "unknown key"),
    (put(ROLE + ["web_search"], "on"), "web_search"),
    (put(ROLE + ["timeout_minutes"], 0), "positive integer"),
    (put(ROLE + ["timeout_minutes"], True), "positive integer"),
    (put(RUNTIME + ["sandbox"], "read-only"), "sandbox is fixed"),
    (put(RUNTIME + ["codex_command"], ["C:/x/codex.cmd"]), "shim"),
    (put(RUNTIME + ["codex_command"], ["C:/x/codex.BAT"]), "shim"),
    (put(RUNTIME + ["codex_command"], []), "non-empty list"),
    (put(RUNTIME + ["codex_command"], ["<absolute path>"]), "placeholder"),
    (put(RUNTIME + ["windows_sandbox"], "off"), "windows_sandbox"),
    (put(RUNTIME + ["permission_profile"], ":danger-full-access"), "custom profile"),
    (put(RUNTIME + ["permission_profile"], "has space"), "white-space"),
    (put(RUNTIME + ["env_allow"], ["ANTHROPIC_API_KEY"]), "credential-like"),
    (put(RUNTIME + ["env_allow"], ["MY_TOKEN"]), "credential-like"),
    (put(RUNTIME + ["env_allow"], "PATH"), "list of variable names"),
    (put(RUNTIME + ["scratch_dir"], "/abs/scratch"), "relative path"),
    (put(RUNTIME + ["scratch_dir"], "../out"), "relative path"),
    (put(RUNTIME + ["python_dir"], "..\\up"), "relative path"),
    (put(RUNTIME + ["check_timeout_seconds"], 0), "positive integer"),
    (put(RUNTIME + ["extra_deny_paths"], "x"), "expected a list"),
    (put(["usage", "cache_warn_ratio"], 0), "above 0"),
    (put(["usage", "cache_warn_ratio"], 1.5), "above 0"),
    (put(["usage", "stale_minutes"], 0), "positive integer"),
]


@pytest.mark.parametrize(("change", "match"), REFUSALS)
def test_config_refusals(world: World, change: Any, match: str) -> None:
    world.write_config(change)
    with pytest.raises(SystemExit, match=match):
        cb.load_codex_config(world.config)
    with pytest.raises(
        SystemExit
    ):  # the same refusal reaches the CLI before anything is registered
        world.start()
    assert not cw.REGISTRY.exists()


def test_config_overrides_are_honoured(world: World) -> None:
    def change(cfg: dict[str, Any]) -> None:
        cfg["runtime"].update(
            windows_sandbox=None,
            permission_profile="other-profile",
            extra_deny_paths=["extra/dir"],
            codex_home=None,
        )
        cfg["roles"]["codex-dev"].update(
            model="m2", effort="medium", web_search="live", timeout_minutes=5
        )

    world.write_config(change)
    assert world.start() == 0
    argv = world.execs()[0]["argv"]
    joined = " ".join(argv)
    assert 'default_permissions="other-profile"' in argv and "windows.sandbox" not in joined
    assert 'web_search="live"' in argv and 'model_reasoning_effort="medium"' in argv
    assert cb.toml_string(str(world.root / "extra" / "dir")) in joined
    assert world.entry()["timeout_minutes"] == 5


def test_committed_profiles_are_refused_until_the_placeholders_are_replaced() -> None:
    with pytest.raises(SystemExit, match="placeholder"):
        cb.load_codex_config()
    raw = json.loads(cb.CONFIG.read_text(encoding="utf-8"))
    assert set(raw) - {"_comment"} == set(cb.TOP_KEYS) and set(raw["runtime"]) == set(
        cb.RUNTIME_KEYS
    )
    assert all(set(role) == set(cb.ROLE_KEYS) for role in raw["roles"].values())
    assert cb.load_usage_settings() == {"stale_minutes": 60, "cache_warn_ratio": 0.5}
    swapped = copy.deepcopy(raw)
    swapped["runtime"]["codex_command"] = [sys.executable]
    for role in swapped["roles"].values():
        role["model"] = "some-model"
    assert cb.validate_runtime(swapped["runtime"])["windows_sandbox"] == "elevated"
    assert all(cb.validate_role(r, e)["effort"] for r, e in swapped["roles"].items())


def test_preflight_names_missing_files(world: World) -> None:
    cx = worker_dict(world)["codex"]
    cb.preflight(cx, world.root)
    with pytest.raises(SystemExit, match="codex executable not found"):
        cb.preflight({**cx, "command": [str(world.tmp / "no-such-codex")]}, world.root)
    (world.python_dir / "python.exe").unlink()
    (world.python_dir / "bin" / "python").unlink()
    with pytest.raises(SystemExit, match="setup_codex_python"):
        cb.preflight(cx, world.root)


# ---- environment (items 3, 4) ---------------------------------------------------------------------------------


def test_child_env_is_an_allowlist_and_exports_the_configured_home(world: World) -> None:
    assert world.start() == 0
    env = world.execs()[0]["env"]
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "OPENAI_API_KEY",
        "GITHUB_TOKEN",
        "SOME_SECRET",
    ):
        assert env[name] is None
    names = world.execs()[0]["env_names"]
    assert not [
        n
        for n in names
        if any(w in n.upper() for w in ("KEY", "TOKEN", "SECRET", "ANTHROPIC", "OPENAI"))
    ]
    assert env["FAKE_ALLOWED"] == "allowed-value"  # runtime.env_allow
    assert env["CODEX_HOME"] == str(world.home)  # a home outside the project root is accepted
    scratch_tmp = str(world.cwd / ".tmp" / "codex-run" / "w1" / "tmp")
    assert env["TEMP"] == env["TMP"] == scratch_tmp
    assert env["PATH"].split(os.pathsep)[0] == str(world.python_dir)
    assert env["PYTHONPATH"] in {
        str(world.root / ".venv" / "Lib" / "site-packages"),
        str(world.root / ".venv" / "lib" / "python3.12" / "site-packages"),
    }


def test_without_a_configured_home_codex_home_is_not_exported(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.write_config(put(RUNTIME + ["codex_home"], None))
    fake_home = world.tmp / "user"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    assert world.start() == 0
    call = world.execs()[0]
    assert call["env"]["CODEX_HOME"] is None
    table = next(a for a in call["argv"] if a.startswith("permissions.project-worker.filesystem="))
    assert cb.toml_string(str(fake_home / ".codex" / "auth.json")) in table


def test_an_ambient_codex_home_is_kept_and_its_auth_file_is_denied(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.write_config(put(RUNTIME + ["codex_home"], None))
    ambient = world.tmp / "ambient-home"
    monkeypatch.setenv("CODEX_HOME", str(ambient))
    assert world.start() == 0
    call = world.execs()[0]
    assert call["env"]["CODEX_HOME"] == str(ambient)
    assert cb.toml_string(str(ambient / "auth.json")) in " ".join(call["argv"])


# ---- startup check, fail closed (item 2) ----------------------------------------------------------------------


def test_startup_check_probes_through_codex_sandbox_with_the_job_permissions(world: World) -> None:
    assert world.start() == 0
    first = world.sandboxes()
    assert len(first) == 3  # control read, the root README, the cwd README
    argv = first[0]["argv"]
    assert argv[:3] == ["sandbox", "-C", str(world.cwd)]
    assert (
        'default_permissions="project-worker"' in argv
        and argv[argv.index("-P") + 1] == "project-worker"
    )
    assert not {"-s", "--sandbox"} & set(argv)
    read = [Path(c["argv"][-1]) for c in first]
    assert read[1:] == [world.root / ".secrets" / "README.md", world.cwd / ".secrets" / "README.md"]
    assert read[0].name == "control.txt"
    # Every send checks again, before the registry marks the worker busy.
    world.plan(turns=[{"thread_id": THREAD_A, "usage": USAGE_1}, {"usage": USAGE_2}])
    assert world.send() == 0
    assert len(world.sandboxes()) == 6


@pytest.mark.parametrize(
    ("sandbox", "match"),
    [
        ({"secrets": "readable"}, "FAILED"),
        ({"secrets": "readable-rc1"}, "FAILED"),
        ({"secrets": "silent-fail"}, "inconclusive"),
        ({"secrets": "crash"}, "inconclusive"),
        ({"secrets": "timeout"}, "could not run"),
        ({"control": "fail"}, "control read failed"),
    ],
)
def test_startup_check_fails_closed(world: World, sandbox: dict[str, str], match: str) -> None:
    world.write_config(put(RUNTIME + ["check_timeout_seconds"], 2))
    world.plan(sandbox=sandbox)
    with pytest.raises(SystemExit, match=match):
        world.start()
    assert not cw.REGISTRY.exists() and world.execs() == []  # nothing registered, no job process


def test_startup_check_refuses_without_a_tracked_readme(world: World) -> None:
    (world.root / ".secrets" / "README.md").unlink()
    (world.cwd / ".secrets" / "README.md").unlink()
    with pytest.raises(SystemExit, match=r"no tracked \.secrets/README\.md"):
        world.start()
    assert world.calls() == []


def test_startup_check_refuses_when_the_codex_command_cannot_start(world: World) -> None:
    world.write_config(put(RUNTIME + ["codex_command"], [str(world.tmp / "missing" / "codex.exe")]))
    with pytest.raises(SystemExit, match="codex executable not found"):
        world.start()
    worker = worker_dict(world, command=[str(world.tmp / "missing" / "codex.exe")])
    with pytest.raises(SystemExit, match="could not run"):
        cb.startup_check(worker, world.root, dict(os.environ))


def test_startup_check_refuses_a_profile_that_lacks_a_deny(world: World) -> None:
    worker = worker_dict(world)
    worker["codex"]["deny"] = [d for d in worker["codex"]["deny"] if not d.endswith("auth.json")]
    with pytest.raises(SystemExit, match="does not deny"):
        cb.startup_check(worker, world.root, dict(os.environ))
    assert world.calls() == []


def test_the_deny_list_covers_the_main_checkout_of_a_worktree(tmp_path: Path) -> None:
    main_root = tmp_path / "main"
    worktree = main_root / ".tmp" / "worktrees" / "wt"
    assert cb.protected_roots(worktree, worktree / "sub") == [worktree, worktree / "sub", main_root]
    assert cb.protected_roots(main_root, main_root) == [main_root]


# ---- outcome from stream events (items 7, 15, 16) -------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "ok"),
    [
        ("ok", True),
        ("retry_error", True),
        ("fail", False),
        ("failed_rc0", False),
        ("no_completed", False),
        ("error_after", False),
    ],
)
def test_status_comes_from_events_not_from_the_exit_code(world: World, mode: str, ok: bool) -> None:
    world.plan(
        turns=[
            {
                "thread_id": THREAD_A,
                "usage": USAGE_1,
                "mode": mode,
                "message": "I stopped: the error is failed",
            }
        ]
    )
    assert world.start() == (0 if ok else 1)
    assert world.entry()["status"].startswith("idle" if ok else "error")
    result = world.ledger()[0]["result"]
    assert result == "ok" if ok else result.startswith("error")


def test_scratch_left_in_the_sandbox_is_cleaned_inside_the_workers_own_dir_only(
    world: World,
) -> None:
    other = world.cwd / ".tmp" / "codex-run" / "other"
    other.mkdir(parents=True)
    (other / "keep.txt").write_text("keep", encoding="utf-8")
    outside = world.cwd / "tracked.txt"
    outside.write_text("keep", encoding="utf-8")
    world.plan(turns=[{"thread_id": THREAD_A, "usage": USAGE_1, "mode": "leave_scratch"}])
    assert world.start() == 0
    assert not (world.cwd / ".tmp" / "codex-run" / "w1").exists()
    assert (other / "keep.txt").is_file() and outside.is_file()


def test_clean_scratch_refuses_a_directory_outside_the_checkout(tmp_path: Path) -> None:
    checkout, elsewhere = tmp_path / "wt", tmp_path / "elsewhere"
    checkout.mkdir()
    elsewhere.mkdir()
    (elsewhere / "x.txt").write_text("x", encoding="utf-8")
    assert cw.clean_scratch({"scratch": str(elsewhere)}, str(checkout))
    assert (elsewhere / "x.txt").is_file()
    assert cw.clean_scratch({"scratch": str(checkout)}, str(checkout))  # the checkout itself


def test_timeout_stops_the_whole_process_tree(world: World) -> None:
    world.plan(turns=[{"thread_id": THREAD_A, "usage": USAGE_1, "mode": "hang"}])
    real = cw.run_turn
    seen: list[dict[str, Any]] = []
    world.monkeypatch.setattr(
        cw, "run_turn", lambda name, worker, *a, **k: seen.append(worker) or 0
    )
    assert world.start() == 0
    world.monkeypatch.setattr(cw, "run_turn", real)
    started = cw.load()["w1"]
    assert started["status"] == "busy"
    rc = real(
        "w1", {**seen[0], "_usage": cb.load_usage_settings(world.config)}, "brief", False, 0.08, 1
    )
    assert rc == 1
    child = int((world.record / "child.pid").read_text(encoding="utf-8"))
    assert not cw.pid_alive(child)
    assert world.entry()["status"].startswith("error")


# ---- usage, ledger, cache warning (items 18, 19, 20) ----------------------------------------------------------


def test_the_ledger_subtracts_cumulative_usage_and_warns_from_the_second_turn(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.plan(
        turns=[
            {"thread_id": THREAD_A, "usage": USAGE_1},
            {"usage": USAGE_2},
            {"usage": USAGE_3},
        ]
    )
    assert world.start() == 0
    assert capsys.readouterr().err == ""  # turn 1 has cached 0 of 1000 and still no warning
    assert world.send() == 0
    assert (
        "WARNING: w1 turn 2: cached_input_tokens 200 is 10% of input_tokens 2000"
        in capsys.readouterr().err
    )
    assert world.send() == 0
    assert "WARNING" not in capsys.readouterr().err
    one, two, three = world.ledger()
    assert (one["input_tokens"], one["cached_input_tokens"], one["output_tokens"]) == (1000, 0, 50)
    assert (two["input_tokens"], two["cached_input_tokens"], two["output_tokens"]) == (
        2000,
        200,
        70,
    )
    assert (three["input_tokens"], three["cached_input_tokens"]) == (3000, 2700)
    assert [r["usage_basis"] for r in (one, two, three)] == ["first-turn", "delta", "delta"]
    assert one["cache_write_input_tokens"] is None  # absent in the stream: unknown, never 0
    assert two["warnings"] and not one["warnings"] and not three["warnings"]
    for row in (one, two):
        assert (row["worker"], row["backend"], row["model"], row["effort"], row["task"]) == (
            "w1", "codex", "test-model", "high", "T-TEST",
        )  # fmt: skip
        assert row["seconds"] >= 0 and row["result"] == "ok"
        assert (
            row["usage_before"]["status"] == "unknown" and row["usage_after"]["status"] == "unknown"
        )


def test_usage_delta_rules() -> None:
    first = {
        "input_tokens": 10,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": None,
        "output_tokens": 1,
    }
    second = {
        "input_tokens": 30,
        "cached_input_tokens": 5,
        "cache_write_input_tokens": 4,
        "output_tokens": 3,
    }
    assert cb.usage_delta(second, first) == (
        {
            "input_tokens": 20,
            "cached_input_tokens": 5,
            "cache_write_input_tokens": 4,
            "output_tokens": 2,
        },
        "delta",
    )
    assert cb.usage_delta(first, second) == (first, "reported-not-cumulative")
    assert cb.usage_delta(None, first) == (None, "none")
    assert cb.usage_fields(
        {"input_tokens": True, "output_tokens": -1, "cached_input_tokens": "3"}
    ) == dict.fromkeys(cb.USAGE_FIELDS)


def test_cache_warning_uses_codex_field_names_and_skips_the_first_turn() -> None:
    assert us.cache_warning(1, 1000, 0, 0.5) is None
    assert us.cache_warning(2, 1000, 499, 0.5) is not None
    assert us.cache_warning(2, 1000, 500, 0.5) is None
    assert us.cache_warning(3, 0, 0, 0.5) is None and us.cache_warning(3, None, None, 0.5) is None
    assert us.cache_warning(3, 100, None, 0.5) is None


def test_claude_token_totals_count_the_whole_prompt_as_input() -> None:
    totals = cw.claude_token_totals(
        {
            "m": {
                "inputTokens": 5,
                "cacheReadInputTokens": 90,
                "cacheCreationInputTokens": 5,
                "outputTokens": 7,
            }
        }
    )
    assert totals == {
        "input_tokens": 100, "cached_input_tokens": 90, "cache_write_input_tokens": 5, "output_tokens": 7
    }  # fmt: skip
    assert set(cw.claude_token_totals({}).values()) == {None}


def test_record_ledger_writes_claude_rows_and_never_hides_a_ledger_failure(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = {
        "backend": "claude",
        "model": "m",
        "effort": "low",
        "label": "T",
        "_usage": {"cache_warn_ratio": 0.5},
    }
    cw.record_ledger(
        worker,
        "c1",
        2,
        1.26,
        "ok",
        {"input_tokens": 100, "cached_input_tokens": 10},
        None,
        None,
        "turn",
    )
    row = world.ledger()[0]
    assert row["backend"] == "claude" and row["seconds"] == 1.3 and row["warnings"]
    cw.record_ledger(
        {**worker, "_usage": None}, "c1", 2, 1.0, "ok", None, None, None, "turn"
    )  # no settings: skipped
    assert len(world.ledger()) == 1
    monkeypatch.setattr(us, "append_ledger", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    cw.record_ledger(worker, "c1", 1, 1.0, "ok", {}, None, None, "turn")
    assert "ledger row not written (disk full)" in capsys.readouterr().err


# ---- usage snapshot -------------------------------------------------------------------------------------------


def session_row(
    minutes_primary: int | None,
    minutes_secondary: int | None,
    stamp: str,
    reset: int = 4_000_000_000,
) -> str:
    def window(minutes: int | None, used: float) -> dict[str, Any] | None:
        return (
            None
            if minutes is None
            else {"used_percent": used, "window_minutes": minutes, "resets_at": reset}
        )

    payload = {
        "type": "token_count",
        "info": {
            "total_token_usage": {"input_tokens": 9, "cached_input_tokens": 3, "output_tokens": 2}
        },
        "rate_limits": {
            "plan_type": "plus",
            "primary": window(minutes_primary, 11.0),
            "secondary": window(minutes_secondary, 22.0),
        },
    }
    return json.dumps({"timestamp": stamp, "type": "event_msg", "payload": payload})


def put_session(home: Path, lines: list[str], thread: str = THREAD_A) -> Path:
    folder = home / "sessions" / "2026" / "11" / "07"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"rollout-2026-11-07T10-00-00-{thread}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


NOW = us.parse_time("2026-11-07T10:05:00Z")
assert NOW is not None


def test_windows_are_named_by_window_minutes_and_absent_ones_are_not_invented(
    tmp_path: Path,
) -> None:
    put_session(tmp_path, ["{broken", session_row(10080, 300, "2026-11-07T10:00:00Z")])
    snap = us.codex_snapshot(tmp_path, NOW, 60)
    assert snap["status"] == "ok" and snap["plan_type"] == "plus"
    assert {w["label"]: w["window_minutes"] for w in snap["windows"]} == {
        "weekly": 10080,
        "5h": 300,
    }
    assert {w["label"]: w["used_percent"] for w in snap["windows"]} == {"weekly": 11.0, "5h": 22.0}
    assert snap["total_token_usage"]["cached_input_tokens"] == 3
    put_session(tmp_path, [session_row(10080, None, "2026-11-07T10:00:00Z")])
    only = us.codex_snapshot(tmp_path, NOW, 60)
    assert [w["label"] for w in only["windows"]] == ["weekly"]  # no 5h window: none invented
    assert (
        us.window_label(90) == "90m"
        and us.window_label(2880) == "2d"
        and us.window_label(300) == "5h"
    )


def test_absent_data_is_unknown_and_an_idle_provider_is_not_stale_by_row_age(
    tmp_path: Path,
) -> None:
    assert us.codex_snapshot(tmp_path, NOW, 60)["status"] == "unknown"  # no sessions directory
    put_session(tmp_path, [json.dumps({"type": "session_meta", "payload": {}})])
    assert us.codex_snapshot(tmp_path, NOW, 60)["reason"].startswith("no token_count")
    # A row hours old whose windows have not reset yet is still the current usage (a row moves only on a call).
    put_session(tmp_path, [session_row(300, None, "2026-11-07T10:00:00Z")])
    idle = us.codex_snapshot(tmp_path, NOW + 3 * 3600, 60)
    assert idle["status"] == "ok" and idle["age_minutes"] > 180
    assert [(w["state"], w["used_percent"]) for w in idle["windows"]] == [("ok", 11.0)]


def test_a_window_past_its_reset_counts_as_zero_and_one_without_reset_needs_a_fresh_row(
    tmp_path: Path,
) -> None:
    put_session(tmp_path, [session_row(300, 10080, "2026-11-07T10:00:00Z", reset=int(NOW) - 10)])
    reset = us.codex_snapshot(tmp_path, NOW, 60)
    assert [(w["state"], w["used_percent"]) for w in reset["windows"]] == [("reset", 0.0)] * 2
    assert us.ledger_usage(reset)["windows"][0]["used_percent"] == 0.0
    undated = {"primary": {"used_percent": 40, "window_minutes": 300}}
    assert us.windows_of(undated, NOW, fresh=True)[0]["state"] == "ok"
    stale = us.windows_of(undated, NOW, fresh=False)[0]
    assert (stale["state"], stale["used_percent"]) == ("unknown", None)


def test_a_failing_provider_reports_unknown_and_does_not_stop_the_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing_cli(*_args: Any) -> dict[str, Any]:
        raise SystemExit("no executable found")  # not an Exception subclass

    monkeypatch.setattr(us, "codex_snapshot", missing_cli)
    result = us.collect(tmp_path, None, 60, NOW)
    assert result["codex"]["status"] == "unknown" and "SystemExit" in result["codex"]["reason"]
    assert result["claude"]["status"] == "unknown" and result["antigravity"]["status"] == "unknown"
    assert result["collected_at"]


def test_collect_reports_claude_from_the_pm_file_and_antigravity_unknown(tmp_path: Path) -> None:
    claude = tmp_path / "claude-usage.json"
    assert us.collect(tmp_path, None, 60, NOW)["claude"]["status"] == "unknown"
    assert us.collect(tmp_path, claude, 60, NOW)["claude"]["reason"].startswith("file missing")
    claude.write_text("[1]", encoding="utf-8")
    assert us.collect(tmp_path, claude, 60, NOW)["claude"]["reason"] == "file is not a JSON object"
    claude.write_text(json.dumps({"five_hour": 12}), encoding="utf-8")
    fresh = us.collect(tmp_path, claude, 60, claude.stat().st_mtime + 60)
    assert fresh["claude"]["status"] == "ok" and fresh["claude"]["data"] == {"five_hour": 12}
    assert (
        us.collect(tmp_path, claude, 60, claude.stat().st_mtime + 7200)["claude"]["reason"]
        == "stale"
    )
    result = us.collect(tmp_path, claude, 60, NOW)
    assert result["antigravity"]["status"] == "unknown" and result["collected_at"].endswith(
        "+00:00"
    )
    assert set(result) == {"collected_at", "claude", "codex", "antigravity"}


def test_snapshot_cli_needs_no_filled_in_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    put_session(tmp_path / "h", [session_row(300, None, "2026-11-07T10:00:00Z")])
    monkeypatch.setattr("sys.argv", ["usage_snapshot.py", "--codex-home", str(tmp_path / "h")])
    assert us.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["codex"]["status"] in {"ok", "unknown"} and out["antigravity"]["status"] == "unknown"


# ---- purge (item 5) -------------------------------------------------------------------------------------------


def test_purge_removes_only_the_exact_codex_session_file(world: World, tmp_path: Path) -> None:
    mine = put_session(world.home, ["x"], THREAD_A)
    sibling_file = put_session(world.home, ["x"], THREAD_B)
    other_day = world.home / "sessions" / "2026" / "11" / "06"
    other_day.mkdir(parents=True)
    different = other_day / f"rollout-2026-11-06T09-00-00-{THREAD_B}.jsonl"
    different.write_text("x", encoding="utf-8")
    lookalike = mine.with_name(f"notes-{THREAD_A}.jsonl")
    lookalike.write_text("x", encoding="utf-8")
    archived = world.home / "archived_sessions"
    archived.mkdir()
    (archived / mine.name).write_text("x", encoding="utf-8")
    other_project_home = tmp_path / "other-home"
    foreign = put_session(other_project_home, ["x"], THREAD_A)
    claude_log = tmp_path / ".claude" / "projects" / "slug" / f"{THREAD_A}.jsonl"
    claude_log.parent.mkdir(parents=True)
    claude_log.write_text("x", encoding="utf-8")
    assert world.start() == 0
    assert world.run("retire", "--name", "w1", "--purge-transcript") == 0
    assert not mine.exists()
    for kept in (
        sibling_file,
        different,
        lookalike,
        archived / mine.name,
        foreign,
        claude_log,
        world.home / "sessions",
    ):
        assert kept.exists(), kept
    assert world.entry()["status"] == "retired"


def test_purge_session_refuses_a_non_canonical_id_and_never_follows_links(
    world: World, tmp_path: Path
) -> None:
    for bad in ("", "../x", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa".upper(), THREAD_A + "0", "*"):
        with pytest.raises(SystemExit, match="canonical UUID"):
            cb.purge_session(world.home, bad)
    real = tmp_path / "real-sessions"
    victim = put_session(real, ["x"], THREAD_A)
    (world.home / "sessions").mkdir(parents=True)
    if make_link(world.home / "sessions" / "linked", real / "sessions"):
        assert cb.purge_session(world.home, THREAD_A) == []
        assert victim.exists()
    failed: list[str] = []
    assert cb.purge_session(world.home / "missing", THREAD_A, failed) == [] and failed == []


def test_retire_without_a_captured_thread_deletes_nothing(world: World) -> None:
    keep = put_session(world.home, ["x"], THREAD_A)
    world.plan(turns=[{"mode": "no_thread", "usage": USAGE_1}])
    assert world.start() == 1
    assert world.run("retire", "--name", "w1", "--purge-transcript") == 0
    assert keep.exists()


def test_retire_cleans_the_scratch_directory_of_the_worker(world: World) -> None:
    assert world.start() == 0
    scratch = world.cwd / ".tmp" / "codex-run" / "w1"
    scratch.mkdir(parents=True)
    (scratch / "left.txt").write_text("x", encoding="utf-8")
    assert world.run("retire", "--name", "w1") == 0
    assert not scratch.exists()


def test_status_shows_the_backend(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.start() == 0
    capsys.readouterr()
    assert world.run("status", "--json") == 0
    (row,) = json.loads(capsys.readouterr().out)
    assert row["backend"] == "codex" and row["model"] == "test-model"
    assert world.run("status") == 0
    assert "w1: codex:test-model/high idle" in capsys.readouterr().out


# ---- interpreter copy (setup_codex_python.py) -----------------------------------------------------------------


def make_base(path: Path) -> Path:
    (path / "Lib" / "site-packages" / "pkg").mkdir(parents=True)
    (path / "Lib" / "__pycache__").mkdir()
    (path / "DLLs").mkdir()
    for rel in (
        "python.exe",
        "python312.dll",
        "vcruntime140.dll",
        "Lib/os.py",
        "Lib/site-packages/pkg/m.py",
        "Lib/__pycache__/os.pyc",
        "DLLs/a.pyd",
        "pythonw.exe",
    ):
        (path / rel).write_text(rel, encoding="utf-8")
    return path


def test_interpreter_copy_reads_the_base_and_skips_site_packages(tmp_path: Path) -> None:
    setup = cw.sibling("setup_codex_python")
    root = tmp_path / "root"
    root.mkdir()
    base = make_base(tmp_path / "base")
    before = sorted(p.relative_to(base).as_posix() for p in base.rglob("*"))
    manifest = setup.build(base, root / ".tmp" / "codex-python", root)
    out = root / ".tmp" / "codex-python"
    assert (
        (out / "python.exe").is_file()
        and (out / "python312.dll").is_file()
        and (out / "DLLs" / "a.pyd").is_file()
    )
    assert (out / "Lib" / "os.py").is_file()
    assert (
        not (out / "Lib" / "site-packages").exists() and not (out / "Lib" / "__pycache__").exists()
    )
    assert not (out / "pythonw.exe").exists() and manifest["lib_files"] == 1
    assert (
        sorted(p.relative_to(base).as_posix() for p in base.rglob("*")) == before
    )  # the base is only read


def test_interpreter_copy_refusals(tmp_path: Path) -> None:
    setup = cw.sibling("setup_codex_python")
    root = tmp_path / "root"
    root.mkdir()
    base = make_base(tmp_path / "base")
    with pytest.raises(SystemExit, match="inside the project root"):
        setup.build(base, tmp_path / "elsewhere", root)
    with pytest.raises(SystemExit, match="inside the project root"):
        setup.build(base, root, root)
    with pytest.raises(SystemExit, match="not a Windows CPython"):
        setup.build(tmp_path / "no-python", root / "out", root)
    unknown = root / "out"
    unknown.mkdir()
    (unknown / "precious.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit, match="not a previous copy"):
        setup.build(base, unknown, root, force=True)
    assert (unknown / "precious.txt").is_file()
    (unknown / "precious.txt").unlink()
    unknown.rmdir()
    setup.build(base, root / "out", root)
    with pytest.raises(SystemExit, match="--force"):
        setup.build(base, root / "out", root)
    setup.build(base, root / "out", root, force=True)
    assert setup.base_of(make_cfg(tmp_path)) == Path("C:/Base/Python")


def make_cfg(tmp_path: Path) -> Path:
    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = C:/Base/Python\nversion = 3.12\n", encoding="utf-8")
    return venv


def test_the_fake_codex_double_is_labelled_and_never_real() -> None:
    assert "TEST DOUBLE" in FAKE.read_text(encoding="utf-8").splitlines()[0]
    done = subprocess.run(
        [sys.executable, "-B", str(FAKE)], capture_output=True, text=True, check=False
    )
    assert done.returncode != 0  # without a plan it cannot do anything
