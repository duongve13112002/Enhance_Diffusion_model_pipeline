"""Offline decision-605 tests: every process, Git listing and ACL effect is a double."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import worktree_acl as acl  # noqa: E402 - select the staged tool module explicitly


def synthetic_gitdir(root, wt):
    """Owned text fixtures only; no Git repository or command is created."""
    metadata = root / ".git/worktrees" / wt.name
    metadata.mkdir(parents=True, exist_ok=True)
    (wt / ".git").write_text("gitdir: " + str(metadata), encoding="utf8")
    (metadata / "gitdir").write_text(str(wt / ".git"), encoding="utf8")


@pytest.fixture
def acl_world(tmp_path, monkeypatch):
    # OS trust metadata is doubled here; native_authority tests exercise that
    # boundary separately, and real installation/shadow checks are PM-only.
    monkeypatch.setattr(
        acl.native, "resolve", lambda root, command, **kw: Path(acl.native.absolute(command))
    )
    monkeypatch.setattr(
        acl.native, "windows_roots", lambda: (tmp_path / "native-os", tmp_path / "native-programs")
    )
    root = tmp_path / "root"
    wt = root / ".tmp/worktrees/worker"
    wt.mkdir(parents=True)
    synthetic_gitdir(root, wt)
    cfg = {
        "worktrees_dir": ".tmp/worktrees",
        "lease_dir": ".tmp/leases",
        "git_command": str(tmp_path / "host-native/git.exe"),
        "powershell_command": str(tmp_path / "host-native/powershell.exe"),
        "icacls_command": str(tmp_path / "host-native/icacls.exe"),
        "timeout_seconds": 31,
        "state_dir": "tools/agent-workflow/.tmp/native-authority",
        "trusted_extra_principals": [],
        "worker_principals": [],
    }
    calls = []
    observations = iter(["D:", "D:AI"])

    def run(argv, **kwargs):
        calls.append(argv)
        assert kwargs["timeout"] == cfg["timeout_seconds"]
        if argv[0] == cfg["git_command"]:
            return SimpleNamespace(returncode=0, stdout=f"worktree {wt}\0HEAD test\0\0")
        if argv[0] == cfg["powershell_command"]:
            return SimpleNamespace(returncode=0, stdout=next(observations))
        assert argv == [cfg["icacls_command"], str(wt), "/reset", "/T", "/C", "/Q"]
        return SimpleNamespace(returncode=0, stdout="")

    return root, wt, cfg, calls, run


def test_missing_ai_resets_only_registered_worktree_then_rechecks(acl_world):
    root, wt, cfg, calls, run = acl_world
    observed = acl.check(root, wt, cfg, runner=run, platform="win32")
    assert [Path(x[0]).name for x in calls] == [
        "git.exe",
        "powershell.exe",
        "git.exe",
        "icacls.exe",
        "powershell.exe",
    ]
    assert observed[-1]["flags"] == "AI"


@pytest.mark.parametrize("field", ["git_command", "powershell_command", "icacls_command"])
def test_configured_absolute_acl_command_reaches_runner_and_invalid_is_refused(
    acl_world: Any, field: str
) -> None:
    root, wt, cfg, calls, run = acl_world
    cfg[field] = str(root.parent / "alternate-install" / Path(cfg[field]).name)
    acl.check(root, wt, cfg, runner=run, platform="win32")
    assert any(argv[0] == cfg[field] for argv in calls)
    with pytest.raises(ValueError):
        acl.check(root, wt, {**cfg, field: "relative.exe"}, runner=run, platform="win32")


def test_root_ancestor_flags_do_not_block_valid_worktree(acl_world):
    root, wt, cfg, calls, run = acl_world
    acl.check(root, wt, cfg, runner=run, platform="win32")
    assert all(str(root) not in argv for argv in calls if argv[0] != cfg["git_command"])


@pytest.mark.parametrize("mode", ["reset_failure", "still_missing", "malformed", "timeout"])
def test_reset_failure_or_missing_ai_refuses_turn(acl_world, mode):
    root, wt, cfg, _calls, run = acl_world

    def bad(argv, **kwargs):
        if mode == "timeout":
            import subprocess

            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if argv[0] == cfg["icacls_command"] and mode == "reset_failure":
            return SimpleNamespace(returncode=1, stdout="")
        if argv[0] == cfg["powershell_command"] and mode in {"still_missing", "malformed"}:
            return SimpleNamespace(
                returncode=0, stdout="D:" if mode == "still_missing" else "invalid"
            )
        return run(argv, **kwargs)

    with pytest.raises(ValueError):
        acl.check(root, wt, cfg, runner=bad, platform="win32")


@pytest.mark.parametrize(
    "kind", ["root", "container", "ordinary", "unregistered", "link", "nested_link"]
)
def test_nonregistered_root_link_or_nested_reparse_never_resets(acl_world, kind, monkeypatch):
    root, wt, cfg, calls, run = acl_world
    target = {"root": root, "container": wt.parent, "ordinary": root / "ordinary"}.get(kind, wt)
    if kind == "ordinary":
        target.mkdir()
    if kind in {"link", "nested_link"}:
        sentinel = wt if kind == "link" else wt / "nested"
        sentinel.mkdir(exist_ok=True)
        original = Path.is_junction
        monkeypatch.setattr(Path, "is_junction", lambda p: p == sentinel or original(p))
        if kind == "nested_link":
            original_lstat = Path.lstat
            import stat

            def lstat(p):
                if p == sentinel:
                    return SimpleNamespace(
                        st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
                    )
                return original_lstat(p)

            monkeypatch.setattr(Path, "lstat", lstat)
    if kind == "unregistered":
        real = run

        def run(argv, **kwargs):
            if argv[0] == cfg["git_command"]:
                return SimpleNamespace(returncode=0, stdout=f"worktree {root}\0")
            return real(argv, **kwargs)

    with pytest.raises(ValueError):
        acl.check(root, target, cfg, runner=run, platform="win32")
    assert not any(call[0] == cfg["icacls_command"] for call in calls)


def test_after_turn_always_resets_even_with_ai(acl_world):
    root, wt, cfg, calls, run = acl_world

    def already(argv, **kwargs):
        if argv[0] == cfg["powershell_command"]:
            calls.append(argv)
            return SimpleNamespace(returncode=0, stdout="D:AI")
        return run(argv, **kwargs)

    acl.check(root, wt, cfg, after=True, runner=already, platform="win32")
    assert sum(call[0] == cfg["icacls_command"] for call in calls) == 1


def test_acl_missing_invalid_and_nondefault_fields(acl_world):
    _, _, cfg, _, _ = acl_world
    for key in cfg:
        missing = dict(cfg)
        missing.pop(key)
        with pytest.raises(ValueError):
            acl.validate(missing)
    for value in [0, True, -1, "60"]:
        with pytest.raises(ValueError):
            acl.validate({**cfg, "timeout_seconds": value})
    assert acl.validate({**cfg, "timeout_seconds": 19})["timeout_seconds"] == 19


def test_linux_never_calls_windows_tools(acl_world):
    root, wt, cfg, calls, run = acl_world
    assert acl.check(root, wt, cfg, runner=run, platform="linux") == []
    assert not calls


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=15))
def test_property_reset_target_is_registered_owned_worktree(name):
    cfg = {
        "worktrees_dir": ".tmp/worktrees",
        "lease_dir": ".tmp/leases",
        "git_command": str(Path.cwd() / "test-native-git.exe"),
        "powershell_command": str(Path.cwd() / "test-native-pwsh.exe"),
        "icacls_command": str(Path.cwd() / "test-native-acl.exe"),
        "timeout_seconds": 10,
        "state_dir": "tools/agent-workflow/.tmp/native-authority",
        "trusted_extra_principals": [],
        "worker_principals": [],
    }
    calls = []
    with pytest.raises(ValueError):
        acl.check(
            Path.cwd(),
            Path.cwd() / name,
            cfg,
            runner=lambda argv, **kw: calls.append(argv),
            platform="win32",
        )
    assert not calls


def test_worktree_lease_blocks_overlap_and_releases_on_failure(acl_world):
    root, wt, cfg, _, _ = acl_world
    with pytest.raises(RuntimeError), acl.lease(root, wt, cfg) as owned:
        assert owned.is_file()
        with pytest.raises(ValueError, match="lease is held"), acl.lease(root, wt, cfg):
            pytest.fail("overlap admitted")
        raise RuntimeError("labelled turn failure")
    assert not owned.exists()


def test_lease_directory_override_has_effect_and_missing_is_refused(acl_world):
    root, wt, cfg, _, _ = acl_world
    changed = {**cfg, "lease_dir": ".tmp/custom-turn-locks"}
    with acl.lease(root, wt, changed) as owned:
        assert owned.parent == root / ".tmp/custom-turn-locks"
    missing = dict(cfg)
    missing.pop("lease_dir")
    with pytest.raises(ValueError):
        acl.validate(missing)


def test_unverified_tree_retains_lease_and_blocks_both_native_backends(acl_world):
    root, wt, cfg, _, _ = acl_world
    with pytest.raises(acl.TreeUnverifiedError), acl.lease(root, wt, cfg) as owned:
        raise acl.TreeUnverifiedError("synthetic descendants still present")
    assert owned.is_file()
    with pytest.raises(ValueError, match="lease is held"), acl.lease(root, wt, cfg):
        pytest.fail("unverified tree's worktree admitted another turn")
    owned.unlink()  # Test-owned stale receipt; no native process exists.


def test_acl_executable_directory_and_deadline_overrides_reach_runner(acl_world):
    root, _, cfg, _, _ = acl_world
    wt = root / ".tmp/different-worktrees/worker"
    wt.mkdir(parents=True)
    synthetic_gitdir(root, wt)
    cfg = {
        **cfg,
        "worktrees_dir": ".tmp/different-worktrees",
        "git_command": str(root.parent / "host-native/alternate-git.exe"),
        "powershell_command": str(root.parent / "host-native/alternate-pwsh.exe"),
        "icacls_command": str(root.parent / "host-native/alternate-acl.exe"),
        "timeout_seconds": 27,
        "state_dir": "tools/agent-workflow/.tmp/alternate-host-state",
    }
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        assert kwargs["timeout"] == 27
        assert kwargs["env"]["TEMP"] == str(root / cfg["state_dir"])
        output = f"worktree {wt}\0" if argv[0] == cfg["git_command"] else "D:AI"
        return SimpleNamespace(returncode=0, stdout=output)

    acl.check(root, wt, cfg, after=True, runner=run, platform="win32")
    assert [call[0] for call in calls] == [
        cfg["git_command"],
        cfg["powershell_command"],
        cfg["git_command"],
        cfg["icacls_command"],
        cfg["powershell_command"],
    ]
    assert calls[-2] == [cfg["icacls_command"], str(wt), "/reset", "/T", "/C", "/Q"]


def test_codex_precheck_precedes_every_sandbox_call(tmp_path, monkeypatch):
    from test_cli_worker_codex import World, cb, identified_dict

    world = World(tmp_path, monkeypatch)
    # A row as the start gate leaves it (c60d7743 gate, 4f1e4c32 identity): the startup check needs an identified one.
    worker = identified_dict(world)
    events = []
    monkeypatch.setattr(cb, "acl_check", lambda *a: events.append("acl"))

    def reader(argv, **kwargs):
        events.append("sandbox")
        if argv[-1] == "echo":
            return SimpleNamespace(returncode=0, stdout=cb.CONTROL_TOKEN, stderr="")
        return SimpleNamespace(returncode=cb.READER_DENIED, stdout="", stderr="")

    cb.startup_check(worker, world.root, cb.child_env(worker, {}, world.root), runner=reader)
    assert events == ["acl", "sandbox"] * 3


@given(st.uuids(), st.uuids())
def test_property_lease_binding_never_accepts_a_replaced_session(session, replacement):
    if session == replacement:
        return
    for backend in ("agy", "codex"):
        scope = acl.TurnBinding(backend, "owned-worktree", str(session))
        row = {"backend": backend, "cwd": "owned-worktree", "session_id": str(session)}
        assert scope.matches(row)
        assert not scope.matches({**row, "session_id": str(replacement)})
        assert not scope.matches({**row, "cwd": "another-worktree"})
        assert not scope.matches({**row, "backend": "another-backend"})


def test_acl_powershell_child_drops_inherited_module_path(acl_world, monkeypatch):
    _root, _wt, cfg, _calls, _run = acl_world
    monkeypatch.setenv("pSmOdUlEpAtH", "owned-module-canary")
    observed = []

    def native(argv, **kwargs):
        observed.append(kwargs["env"])
        return SimpleNamespace(returncode=0, stdout="AI", stderr="")

    acl.execute(
        [cfg["powershell_command"], "-NoProfile", "-Command", "owned-control"],
        cfg,
        native,
        root=_root,
    )
    assert observed
    assert not any(key.upper() == "PSMODULEPATH" for key in observed[0])


def test_acl_finish_gate_refuses_real_command_failure_despite_success_text(acl_world):
    _root, _wt, cfg, _calls, _run = acl_world
    with pytest.raises(ValueError, match="rc=23"):
        acl.execute(
            [cfg["icacls_command"], "owned-synthetic-target"],
            cfg,
            lambda *a, **kw: SimpleNamespace(
                returncode=23, stdout="Successfully processed", stderr=""
            ),
            root=_root,
        )
