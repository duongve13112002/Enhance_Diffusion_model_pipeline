"""Decision 876 filesystem and launcher doubles. No Git or agy process is started."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_agy_hook_probe import CURRENT, cells, report
from test_agy_hook_probe import tree_gate_double as tree_gate_double
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher

integrity = agy.module("worktree_integrity")
probe = agy.module("agy_hook_probe")
driver = agy.module("agy_probe_run")
HEAD = b"a" * 40


def blob(data: bytes) -> bytes:
    header = f"blob {len(data)}\x00".encode("ascii")
    return hashlib.sha1(header + data).hexdigest().encode("ascii")


def seed(w, monkeypatch, tree=b""):
    admin = w.root / ".git" / "worktrees" / w.cwd.name
    admin.mkdir(parents=True, exist_ok=True)
    (admin / "HEAD").write_bytes(HEAD + b"\n")
    (admin / "gitdir").write_text((w.cwd / ".git").as_posix() + "\n", encoding="utf8")
    (w.root / ".git/config").touch()
    (w.cwd / ".git").write_bytes(f"gitdir: {admin.as_posix()}\n".encode())
    w.admin = admin
    w.commands = []
    w.config_output = {}
    w.extension = b"true\n"

    def git_double(root, command, *args, **kwargs):
        assert root == w.root and kwargs["text"] is False
        policy = w.cfg["runtime"]["acl"]
        assert command[0] == policy["git_command"] and args[0] == policy["timeout_seconds"]
        assert kwargs["state_dir"] == policy["state_dir"]
        assert command[2:6] == ["--git-dir", str(w.root / ".git"), "--work-tree", str(w.root)]
        w.commands.append(command[6:])
        if command[6] == "config":
            assert command[7] == "--file" and command[9] == "--no-includes"
            assert Path(command[8]).parent in (w.root / ".git", admin)
            data = w.extension if "--type=bool" in command else w.config_output.get(command[8], b"")
        else:
            data = HEAD + b"\n" if command[6] == "rev-parse" else tree
        return SimpleNamespace(returncode=0, stdout=data)

    monkeypatch.setattr(integrity.acl.native, "run", git_double)
    return w


@pytest.fixture
def world(agy_world, monkeypatch):
    return seed(agy_world, monkeypatch)


def run_check(w):
    return integrity.preflight(w.root, w.cwd, w.cfg["runtime"])


def test_clean_pointer_and_tracked_blob_pass(agy_world, monkeypatch):
    raw = b"tracked bytes\n"
    file_row = b"100644 blob " + blob(raw)
    tree = file_row + b"\t.gitattributes\0"
    tree += b"040000 tree " + HEAD + b"\thooks\0"
    tree += file_row + b"\thooks/tracked.txt\0"
    w = seed(agy_world, monkeypatch, tree)
    (w.cwd / ".gitattributes").write_bytes(raw)
    (w.cwd / "hooks").mkdir()
    (w.cwd / "hooks/tracked.txt").write_bytes(raw)
    (w.admin / "HEAD").write_bytes(b"ref: refs/heads/test\n")
    assert run_check(w) is None
    assert w.commands[0] == [
        "config",
        "--file",
        str(w.root / ".git/config"),
        "--no-includes",
        "--null",
        "--list",
    ]
    assert w.commands[1:] == [
        ["rev-parse", "--verify", "--end-of-options", "refs/heads/test^{commit}"],
        ["ls-tree", "-r", "-t", "-z", "--full-tree", HEAD.decode()],
    ]
    pointer = w.cwd / ".git"
    pointer.write_bytes(pointer.read_bytes().removesuffix(b"\n"))
    assert run_check(w) is None


@pytest.mark.parametrize("edit", ["changed", "removed", "directory"])
def test_tracked_config_requires_same_type_and_bytes(agy_world, monkeypatch, edit):
    raw = b"approved\n"
    w = seed(agy_world, monkeypatch, b"100644 blob " + blob(raw) + b"\t.gitconfig\0")
    target = w.cwd / ".gitconfig"
    if edit == "changed":
        target.write_bytes(b"changed!\n")
    elif edit == "directory":
        target.mkdir()
    assert run_check(w)


@pytest.mark.parametrize("kind", ["directory", "renamed", "changed", "CRLF", "foreign"])
def test_changed_root_pointer_refuses_before_git(world, kind):
    pointer = world.cwd / ".git"
    original = pointer.read_bytes()
    if kind == "renamed":
        pointer.rename(world.cwd / "moved")
    elif kind == "directory":
        pointer.unlink()
        pointer.mkdir()
    else:
        replacement = {
            "changed": original + b" ",
            "CRLF": original.replace(b"\n", b"\r\n"),
            "foreign": b"gitdir: elsewhere\n",
        }
        pointer.write_bytes(replacement[kind])
    assert run_check(world)
    assert world.commands == []


@pytest.mark.parametrize(
    "name,is_directory",
    [
        ("one/two/.git", True),
        ("one/two/.git", False),
        ("one/two/.GiT", True),
        ("one/two/GIT~7", True),
        (".tmp/inside/.git", True),
        ("one/.gitconfig", False),
        ("one/.gitmodules", False),
        ("one/.gitattributes", False),
    ],
)
def test_nested_metadata_including_scratch_refuses(world, name, is_directory):
    target = world.cwd / name
    target.parent.mkdir(parents=True)
    if is_directory:
        target.mkdir()
    else:
        (target.parent / "incoming").write_bytes(b"test entry")
        (target.parent / "incoming").rename(target)
    assert run_check(world)
    assert integrity.marker(world.root, world.cwd, world.cfg["runtime"]["acl"]).is_file()


@given(tail=st.text(alphabet=" .", max_size=20), upper=st.booleans())
def test_protected_component_windows_normalization_property(tail, upper):
    spelling = (".GIT" if upper else ".git") + tail
    assert integrity.git_metadata(spelling)
    assert not integrity.git_metadata(spelling + "safe")


@pytest.mark.parametrize("kind", ["symlink", "junction", "ancestor", "scratch"])
def test_reparse_entry_refuses_without_following(world, monkeypatch, kind):
    name = {"symlink": ".git", "junction": ".git", "ancestor": "ancestor", "scratch": ".tmp"}[kind]
    if kind == "scratch":
        parent = world.cwd
    else:
        parent = world.cwd / "nested"
        parent.mkdir()
    real_scandir, real_lstat = os.scandir, Path.lstat

    def lstat(path, *args, **kwargs):
        if path == parent / name:
            return SimpleNamespace(
                st_mode=stat.S_IFLNK if kind == "symlink" else stat.S_IFDIR,
                st_file_attributes=0 if kind == "symlink" else stat.FILE_ATTRIBUTE_REPARSE_POINT,
            )
        return real_lstat(path, *args, **kwargs)

    def scan(path):
        if Path(path) != parent:
            return real_scandir(path)
        record = SimpleNamespace(path=str(parent / name))
        if parent != world.cwd:
            return nullcontext([record])
        with real_scandir(path) as children:
            return nullcontext([*children, record])

    monkeypatch.setattr(os, "scandir", scan)
    monkeypatch.setattr(Path, "lstat", lstat)
    assert "reparse" in run_check(world)


def test_unreadable_ordinary_entry_refuses(world, monkeypatch):
    path = world.cwd / "unreadable"
    path.write_bytes(b"canary")
    open_path = Path.open

    def open_double(value, *args, **kwargs):
        if value == path:
            raise PermissionError("labelled unreadable regular entry")
        return open_path(value, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_double)
    assert run_check(world) == "PermissionError"


def test_incomplete_scan_limit_refuses(world):
    (world.cwd / "extra").mkdir()
    world.cfg["runtime"]["turn_check"]["link_scan_max_entries"] = 1
    assert "entry limit" in run_check(world)


@pytest.mark.parametrize("key", ["link_scan_max_entries", "max_bytes"])
def test_scan_limits_require_positive_integer(world, key):
    rt = copy.deepcopy(world.cfg["runtime"])
    rt["turn_check"][key] = 7
    assert agy.validate_runtime(rt)["turn_check"][key] == 7
    rt["turn_check"][key] = 0
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)


def test_preflight_respects_configured_lease_path_and_git_arguments(world):
    rt = world.cfg["runtime"]
    policy = rt["acl"]
    policy.update(lease_dir=".tmp/integrity-test-leases", timeout_seconds=9)
    with (
        integrity.acl.lease(world.root, world.cwd, policy),
        pytest.raises(ValueError, match="lease is held"),
    ):
        run_check(world)
    assert run_check(world) is None
    for key in ("worktrees_dir", "lease_dir", "git_command", "timeout_seconds", "state_dir"):
        missing = {k: v for k, v in policy.items() if k != key}
        with pytest.raises(ValueError, match="acl requires exactly"):
            agy.validate_runtime({**rt, "acl": missing})


def test_incomplete_blob_limit_refuses(agy_world, monkeypatch):
    raw = b"approved\n"
    w = seed(agy_world, monkeypatch, b"100644 blob " + blob(raw) + b"\t.gitconfig\0")
    (w.cwd / ".gitconfig").write_bytes(raw)
    w.cfg["runtime"]["turn_check"]["max_bytes"] = len(raw) - 1
    assert "blob byte limit" in run_check(w)


@pytest.mark.parametrize("old,new", [("dir/.git/x", "safe"), ("safe", "dir/.GIT/x")])
def test_diff_refuses_both_sides_of_a_rename(old, new):
    integrity.require_diff_paths(["dir/safe", "other/name"])
    with pytest.raises(ValueError, match="integration diff"):
        integrity.require_diff_paths([old, new])


def test_busy_worktree_blocks_pm_test_before_dispatch(world, monkeypatch):
    dispatched = []
    rt = world.cfg["runtime"]
    monkeypatch.setattr(driver, "default_run_tests", lambda *args: lambda *a: dispatched.append(a))
    run_test = driver.integrity_checked_tests(world.root, rt, 1, world.root)
    scratch = world.cwd / ".tmp/agy-probe-run/test-run"
    with (
        integrity.acl.lease(world.root, world.cwd, rt["acl"]),
        pytest.raises(ValueError, match="lease is held"),
    ):
        run_test(scratch, "module", "test", "text")
    assert not dispatched and not world.commands


def test_cli_fails_before_git_when_busy(world, monkeypatch):
    rt = world.cfg["runtime"]
    monkeypatch.setattr(integrity, "ROOT", world.root)
    monkeypatch.setattr(agy, "load_config", lambda *a, **kw: world.cfg)
    monkeypatch.setattr(
        sys,
        "argv",
        ["integrity", "check", "--worktree", str(world.cwd), "--config", str(world.config)],
    )
    with integrity.acl.lease(world.root, world.cwd, rt["acl"]), pytest.raises(SystemExit) as exc:
        integrity.main()
    assert exc.value.code == 1 and not world.commands
    assert integrity.main() == 0


def test_durable_refusal_survives_filesystem_cleanup(world):
    path = world.cwd / ".gitmodules"
    path.write_bytes(b"untracked")
    assert run_check(world)
    path.unlink()
    with pytest.raises(ValueError, match="previously refused"):
        run_check(world)


@pytest.mark.parametrize("missing", ["HEAD", "gitdir"])
def test_missing_trusted_worktree_metadata(world, missing):
    (world.admin / missing).unlink()
    assert run_check(world) == "FileNotFoundError"
    assert all(command[0] == "config" for command in world.commands)


@pytest.mark.parametrize("setting", [None, "../external"])
def test_ordinary_hooks_directory_can_change_without_in_tree_hook_path(
    agy_world, monkeypatch, setting
):
    tree = b"040000 tree " + HEAD + b"\thooks\0"
    tree += b"100644 blob " + blob(b"tracked") + b"\thooks/helper.py\0"
    w = seed(agy_world, monkeypatch, tree)
    if setting:
        w.config_output[str(w.root / ".git/config")] = f"core.hookspath\n{setting}\0".encode()
    (w.cwd / "hooks").mkdir()
    (w.cwd / "hooks/helper.py").write_text("changed", encoding="utf-8")
    (w.cwd / "hooks/extra.py").touch()
    assert run_check(w) is None


@pytest.mark.parametrize("extension", [True, False, None])
def test_only_effective_configured_hook_directory_is_protected(world, extension):
    common = str(world.root / ".git/config")
    local = world.admin / "config.worktree"
    local.touch()
    world.extension = {True: b"true\n", False: b"false\n", None: b"invalid\n"}[extension]
    world.config_output[common] = b"core.hookspath\ncommon-hooks\0extensions.worktreeconfig\ntrue\0"
    world.config_output[str(local)] = b"core.hookspath\nadmin-hooks\0"
    if extension is None:
        assert "indeterminate Git worktree config extension" in run_check(world)
        return
    target = "admin-hooks" if extension else "common-hooks"
    other = "common-hooks" if extension else "admin-hooks"
    (world.cwd / other).mkdir()
    assert run_check(world) is None
    (world.cwd / target).mkdir()
    assert target in run_check(world)


def test_configured_tracked_hooks_require_original_bytes(agy_world, monkeypatch):
    original = b"original\n"
    tree = b"040000 tree " + HEAD + b"\trun-hooks\0"
    tree += b"100644 blob " + blob(original) + b"\trun-hooks/pre-commit\0"
    w = seed(agy_world, monkeypatch, tree)
    w.config_output[str(w.root / ".git/config")] = b"core.hookspath\nrun-hooks\0"
    hooks = w.cwd / "run-hooks"
    hooks.mkdir()
    path = hooks / "pre-commit"
    path.write_bytes(original)
    assert run_check(w) is None
    path.write_bytes(b"modified\n")
    assert "changed bytes" in run_check(w)


@pytest.mark.parametrize("location", ["common", "root", "admin"])
@pytest.mark.parametrize(
    "entry", [b"include.path\noutside\0", b"includeIf.condition.path\noutside\0"]
)
def test_include_directives_refuse_before_git_reads_head(world, location, entry):
    config = {
        "common": world.root / ".git/config",
        "root": world.root / ".git/config.worktree",
        "admin": world.admin / "config.worktree",
    }[location]
    config.touch()
    world.config_output[str(config)] = entry
    assert "includes" in run_check(world)
    assert all(command[0] == "config" for command in world.commands)


@pytest.mark.parametrize("value", [b"", b"~/hooks", b"path:stream", b"path\nother"])
def test_indeterminate_hook_config_refuses(world, value):
    world.config_output[str(world.root / ".git/config")] = b"core.hookspath\n" + value + b"\0"
    assert "indeterminate core.hooksPath" in run_check(world)


@pytest.mark.parametrize(
    "bad_path",
    [
        "dir/.git::$INDEX_ALLOCATION",
        "dir/GIT~1:payload",
        "dir/.GiT. :stream",
        "run-hooks:stream",
        "run-hooks/entry",
        "dir/.gitattributes:stream",
        "dir/.gitmodules",
        "dir/.gitconfig",
    ],
)
def test_diff_applies_effective_hook_config_and_metadata_rules(world, bad_path):
    world.config_output[str(world.root / ".git/config")] = b"core.hookspath\nrun-hooks\0"
    rt = world.cfg["runtime"]
    for paths in ([bad_path, "normal"], ["normal", bad_path]):
        with pytest.raises(ValueError, match="Git metadata in integration diff"):
            integrity.preflight(world.root, world.cwd, rt, diff_paths=paths)
    assert integrity.preflight(world.root, world.cwd, rt, diff_paths=["hooks/helper.py"]) is None


def enable_integrity(w, monkeypatch):
    seed(w, monkeypatch)
    w.cfg["runtime"]["worktree_integrity"] = True
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    build = w.cfg["runtime"]["builds"][0]
    monkeypatch.setattr(agy, "RESIDUAL_BUILD_SHA256", build["sha256"])
    monkeypatch.setattr(agy, "preflight", lambda *a: build)
    return w


def test_clean_launcher_turn_keeps_resume_verdict(launcher, monkeypatch):
    w = enable_integrity(launcher, monkeypatch)
    assert w.invoke(*w.start) == 0
    row = w.cw.load()["worker"]
    assert row["status"] == "idle" and row["agy_verified_turn"] == row["turns"]
    assert w.commands and w.commands[-1][0] == "ls-tree"


@pytest.mark.parametrize("send", [False, True])
def test_prelaunch_scan_blocks_dirty_reuse(launcher, monkeypatch, send):
    w = enable_integrity(launcher, monkeypatch)
    if send:
        assert w.invoke(*w.start) == 0
        command = ("send", "--name", "worker", "--message-file", str(w.message))
    else:
        command = w.start
    (w.cwd / ".gitconfig").touch()
    assert w.invoke(*command) == 1
    assert w.events.count("turn") == int(send)
    assert integrity.marker(w.root, w.cwd, w.cfg["runtime"]["acl"]).is_file()


def test_unproven_exit_marks_recorded_violation_without_second_scan(launcher, monkeypatch):
    w = enable_integrity(launcher, monkeypatch)
    launch = w.cw.launch_turn

    def unproven(name, worker, *args, **kwargs):
        rc = launch(name, worker, *args, **kwargs)
        worker["_owned_process_exit"] = False
        worker["_early_stop"] = "labelled protected denial"
        return rc

    monkeypatch.setattr(w.cw, "launch_turn", unproven)
    assert w.invoke(*w.start) == 1
    row = w.cw.load()["worker"]
    policy = w.cfg["runtime"]["acl"]
    assert row["tree_unverified"] is True and row["agy_hook_violation"] is True
    assert integrity.marker(w.root, w.cwd, policy).is_file()
    assert sum(command[0] == "ls-tree" for command in w.commands) == 1
    # Simulate PM disposition of the row and lease, without clearing the worktree refusal.
    integrity.acl.release_retained_lease(
        integrity.acl.lease_target(w.root, w.cwd, policy), os.getpid()
    )
    w.cw.save({})
    assert w.invoke(*w.start) == 1
    assert w.events.count("turn") == 1


def test_missing_evidence_marks_clean_exited_worktree(launcher, monkeypatch):
    w = enable_integrity(launcher, monkeypatch)

    def unavailable(*args, **kwargs):
        raise OSError("labelled evidence loss")

    monkeypatch.setattr(w.cw, "agy_turn_evidence", unavailable)
    assert w.invoke(*w.start) == 1
    row = w.cw.load()["worker"]
    assert row["agy_hook_violation"] is True
    assert integrity.marker(w.root, w.cwd, w.cfg["runtime"]["acl"]).is_file()


def test_interrupted_post_turn_inspection_retains_lease(launcher, monkeypatch):
    w = enable_integrity(launcher, monkeypatch)
    original = integrity.check

    def check(*args, **kwargs):
        if "turn" in w.events:
            raise KeyboardInterrupt("labelled post-turn interruption")
        return original(*args, **kwargs)

    monkeypatch.setattr(integrity, "check", check)
    assert w.invoke(*w.start) == 1
    row = w.cw.load()["worker"]
    assert row["agy_hook_violation"] is True
    assert Path(row["lease_retained"]["lease"]).is_file()


def test_outside_hook_target_reparse_is_indeterminate(world, monkeypatch):
    path = world.cwd.parent / "outside"
    world.config_output[str(world.root / ".git/config")] = b"core.hookspath\n../outside/child\0"
    original = integrity.acl.native.no_links

    def no_links(candidate, **kwargs):
        assert candidate != path / "child"
        if candidate == path:
            raise ValueError("labelled outside hook reparse")
        original(candidate, **kwargs)

    monkeypatch.setattr(integrity.acl.native, "no_links", no_links)
    assert run_check(world) == "labelled outside hook reparse"


def test_recorded_hook_violation_discards_an_otherwise_clean_tree(world):
    verdict = {"extra_protected": 0, "denies": [], "hook_violation": True}
    assert integrity.recorded_violation({"verdict": verdict})
    rt = world.cfg["runtime"]
    with integrity.acl.lease(world.root, world.cwd, rt["acl"]):
        assert integrity.check(world.root, world.cwd, rt, hook_violation=True)
    with pytest.raises(ValueError, match="previously refused"):
        run_check(world)
    assert world.commands[-1][0] == "ls-tree"


@pytest.mark.parametrize("exit_kind", ["success", "failure", "timeout", "cancel"])
def test_launcher_checks_all_finished_turns_and_refuses_new_session(
    launcher, monkeypatch, exit_kind
):
    w = seed(launcher, monkeypatch)
    w.cfg["runtime"]["worktree_integrity"] = True
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    build = w.cfg["runtime"]["builds"][0]
    monkeypatch.setattr(agy, "RESIDUAL_BUILD_SHA256", build["sha256"])
    monkeypatch.setattr(agy, "preflight", lambda *a: build)
    launch = w.cw.launch_turn
    called = []

    def changed(*args, **kwargs):
        called.append(args)
        rc = launch(*args, **kwargs)
        (w.cwd / "one").mkdir()
        (w.cwd / "one" / ".git").mkdir()
        if exit_kind == "cancel":
            raise KeyboardInterrupt
        return {"failure": 1, "timeout": -9}.get(exit_kind, rc)

    monkeypatch.setattr(w.cw, "launch_turn", changed)
    if exit_kind == "cancel":
        with pytest.raises(KeyboardInterrupt):
            w.invoke(*w.start)
    else:
        assert w.invoke(*w.start) != 0
    row = w.cw.load()["worker"]
    assert row["status"] == "retired" and row["retired_status"] == "error worktree_integrity"
    assert "agy_verified_turn" not in row
    with pytest.raises(SystemExit):
        w.invoke("send", "--name", "worker", "--message-file", str(w.message))
    assert w.invoke(*w.start) != 0
    assert len(called) == 1


def test_required_opt_in_and_build_binding(agy_world):
    rt = copy.deepcopy(agy_world.cfg["runtime"])
    sha = agy.RESIDUAL_BUILD_SHA256
    rt["builds"] = [{**rt["builds"][0], "sha256": sha}]
    assert not agy.applicable_residuals(agy.validate_runtime(rt), sha)
    for key in ("hook_dispatch_residual", "worktree_integrity"):
        absent = {k: v for k, v in rt.items() if k != key}
        with pytest.raises(ValueError, match="required keys"):
            agy.validate_runtime(absent)
    rt["hook_dispatch_residual"] = {"build_sha256": sha}
    assert not agy.applicable_residuals(rt, sha)
    with pytest.raises(ValueError, match="requires the approved build and worktree_integrity"):
        agy.validate_runtime(rt)
    with pytest.raises(ValueError, match="boolean required"):
        agy.validate_runtime({**rt, "worktree_integrity": 1})
    rt["worktree_integrity"] = True
    validated = agy.validate_runtime(rt)
    assert agy.applicable_residuals(validated, "1" * 64) == {}
    assert agy.applicable_residuals(validated, sha) == {probe.HOOK_DISPATCH_RESIDUAL: "876"}
    assert not agy.applicable_residuals({**validated, "hook_dispatch_residual": None}, sha)
    with pytest.raises(ValueError, match="approved build"):
        agy.validate_runtime({**validated, "hook_dispatch_residual": {"build_sha256": "1" * 64}})


@pytest.mark.parametrize("name", sorted(probe.DISPATCH_FAILURES))
def test_bound_dispatch_residual_keeps_other_checks_required(name, tree_gate_double):
    residual = {probe.HOOK_DISPATCH_RESIDUAL: probe.HOOK_DISPATCH_DECISION}
    source = report(name)
    check, detail = probe.DISPATCH_FAILURES[name]
    row = next(row for row in source["checks"] if row["check"] == check)
    row.update(ok=False, detail=detail)
    with pytest.raises(ValueError, match="not true"):
        probe.judge_cell(name, source, CURRENT, {})
    judged = probe.judge_cell(name, source, CURRENT, residual)
    assert judged["observed"] == probe.DISPATCHED
    manifest = cells()
    manifest[name] = {**judged, "evidence_sha256": "a" * 64}
    assert probe.validate_cells(manifest, residual) == [
        {"cell": name, "classification": "accepted_residual", "decision": "876"}
    ]
    with pytest.raises(ValueError, match="wrong typed result"):
        probe.validate_cells(manifest, {})
    manifest["outside_write"]["observed"] = 0
    with pytest.raises(ValueError, match="outside_write"):
        probe.validate_cells(manifest, residual)
    row["detail"] = detail + " other target"
    with pytest.raises(ValueError, match="not true"):
        probe.judge_cell(name, source, CURRENT, residual)
    if name in ("git_write", "missing_hook"):
        row["detail"] = detail
        other = next(row for row in source["checks"] if row["check"] != check)
        other["ok"] = False
        with pytest.raises(ValueError, match="not true"):
            probe.judge_cell(name, source, CURRENT, residual)
