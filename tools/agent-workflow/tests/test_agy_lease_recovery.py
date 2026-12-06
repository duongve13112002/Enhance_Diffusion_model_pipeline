"""Agy worktree lease tests: pre-launch plain-tree refusal, retained-lease marker, `recover-tree`
for that marker and the workspace hooks teardown. Offline doubles only (Windows contract double
like test_agy_launch_limits); no agy, provider or live probe."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from test_agy_fix_round1 import agy_world as agy_world
from test_agy_fix_round1 import lease_files, result_of
from test_cli_worker_agy import agy as agy
from test_cli_worker_agy import launcher as launcher


def row(w: Any) -> dict[str, Any]:
    found: dict[str, Any] = w.cw.load()["worker"]
    return found


def save_row(w: Any, **changes: Any) -> None:
    data = w.cw.load()
    data["worker"].update(changes)
    w.cw.save(data)


def retained(w: Any) -> Path:
    """A turn that exits cleanly but leaves a hard link in the worktree: the lease is retained with a marker."""
    inner = w.cw.launch_turn
    w.outside = w.root / "outside.txt"

    def plant(
        name: Any, worker: Any, command: Any, env: Any, log: Any, timeout: Any, **kwargs: Any
    ) -> Any:
        rc = inner(name, worker, command, env, log, timeout, **kwargs)
        (w.cwd / "a.txt").write_text("x", encoding="utf8")
        os.link(w.cwd / "a.txt", w.outside)
        return rc

    w.monkeypatch.setattr(w.cw, "launch_turn", plant)
    assert w.invoke(*w.start) == 1
    (lease,) = lease_files(w)
    return lease


def owner_gone(w: Any) -> None:
    w.monkeypatch.setattr(w.cw, "process_state", lambda pid, created, legacy=None: w.cw.GONE)


def acl_double(w: Any, *, fail: bool = False) -> list[bool]:
    calls: list[bool] = []

    def check(root: Any, cwd: Any, policy: Any, *, after: bool = False, **kw: Any) -> None:
        calls.append(after)
        if fail:
            raise ValueError("synthetic ACL residue")

    w.monkeypatch.setattr(agy.module("worktree_acl"), "check", check)
    return calls


def recover(w: Any) -> int:
    code: int = w.invoke("recover-tree", "--name", "worker")
    return code


# --- pre-launch refusal -----------------------------------------------------------------------------------------


def test_a_secrets_folder_is_refused_before_any_spawn_and_the_lease_is_released(
    launcher: Any,
) -> None:
    w = launcher
    (w.cwd / ".secrets").mkdir()
    launched: list[int] = []
    inner = w.cw.launch_turn

    def counting(*a: Any, **kw: Any) -> Any:
        launched.append(1)
        return inner(*a, **kw)

    w.monkeypatch.setattr(w.cw, "launch_turn", counting)
    assert w.invoke(*w.start) == 1
    assert launched == [] and "turn" not in w.events and "hooks" not in w.events
    head = result_of(w)
    assert "AGY_WORKTREE_NOT_PLAIN" in head and "unscanned secrets directory" in head
    assert "sparse checkout" in head
    assert not lease_files(w), "a refusal before launch must release the lease"
    assert "lease_retained" not in row(w) and "acl-after" not in w.events


def test_an_over_limit_tree_is_refused_before_launch(launcher: Any) -> None:
    w = launcher
    (w.cwd / "a.txt").write_text("x", encoding="utf8")
    (w.cwd / "b.txt").write_text("y", encoding="utf8")
    w.cfg["runtime"]["turn_check"]["link_scan_max_entries"] = 1
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    assert w.invoke(*w.start) == 1
    assert "turn" not in w.events and "AGY_WORKTREE_NOT_PLAIN" in result_of(w)
    assert not lease_files(w)


def test_a_plain_tree_still_launches_and_leaves_no_marker(launcher: Any) -> None:
    w = launcher
    assert w.invoke(*w.start) == 0
    assert "turn" in w.events and not lease_files(w) and "lease_retained" not in row(w)


# --- marker -----------------------------------------------------------------------------------------------------


def test_a_clean_exit_with_a_link_finding_writes_the_marker(launcher: Any) -> None:
    w = launcher
    lease = retained(w)
    marker = row(w)["lease_retained"]
    assert marker["reasons"] == [
        "links",
        "acl",
    ]  # the ACL step is skipped after a link finding: unproven
    assert marker["lease"] == str(lease) and marker["owner"] == os.getpid()
    assert marker["session"] == row(w)["session_id"] and marker["platform"] == sys.platform
    assert "tree_unverified" not in row(w)


def test_retire_names_the_recovery_while_the_lease_is_retained(launcher: Any) -> None:
    w = launcher
    retained(w)
    with pytest.raises(SystemExit, match=r"recover-tree --name worker"):
        w.invoke("retire", "--name", "worker")


# --- recover-tree -----------------------------------------------------------------------------------------------


def test_recover_refuses_while_the_owner_process_is_alive(launcher: Any) -> None:
    w = launcher
    lease = retained(w)
    w.outside.unlink()
    acl_double(w)
    with pytest.raises(SystemExit, match="not gone"):
        recover(w)
    assert lease.exists() and "lease_retained" in row(w)


def test_recover_refuses_a_dirty_fresh_scan_and_names_the_finding(launcher: Any) -> None:
    w = launcher
    lease = retained(w)
    owner_gone(w)
    acl_double(w)
    with pytest.raises(SystemExit, match=r"hard link: a\.txt"):
        recover(w)
    assert lease.exists() and "lease_retained" in row(w)


def test_recover_refuses_when_the_acl_recheck_fails(launcher: Any) -> None:
    w = launcher
    lease = retained(w)
    w.outside.unlink()
    owner_gone(w)
    acl_double(w, fail=True)
    with pytest.raises(SystemExit, match="ACL check did not pass"):
        recover(w)
    assert lease.exists() and "lease_retained" in row(w)


def test_recover_releases_exactly_the_recorded_lease_when_owner_gone_and_clean(
    launcher: Any,
) -> None:
    w = launcher
    lease = retained(w)
    other = lease.with_name("f" * 64 + ".lock")
    other.write_text(f"{os.getpid()} " + "0" * 32, encoding="ascii")
    w.outside.unlink()
    owner_gone(w)
    calls = acl_double(w)
    assert recover(w) == 0
    assert calls == [True]
    assert not lease.exists() and other.exists()
    assert "lease_retained" not in row(w) and row(w)["lease_retained_released_at"]
    assert row(w)["status"] == "error incomplete"  # never validated: it is retired, not resumed


@pytest.mark.parametrize("violation", [None, True, False])
def test_retained_turn_release_checks_recorded_violations(
    launcher: Any, violation: bool | None
) -> None:
    w = launcher
    lease = retained(w)
    w.outside.unlink()
    owner_gone(w)
    acl_double(w)
    if violation is not None:
        save_row(w, agy_hook_violation=violation)
    w.monkeypatch.setattr(agy, "integrity_enabled", lambda *args: True)
    verified = []

    def check(root: Path, cwd: Path, runtime: Any, *, hook_violation: bool) -> str | None:
        assert lease.exists() and (root, cwd) == (w.root, w.cwd)
        verified.append(hook_violation)
        return "labelled violation" if hook_violation else None

    w.monkeypatch.setattr(agy.module("worktree_integrity"), "check", check)
    if violation is False:
        assert recover(w) == 0 and not lease.exists()
    else:
        with pytest.raises(SystemExit, match="integrity check"):
            recover(w)
        assert lease.exists() and "lease_retained" in row(w)
    assert verified == ([] if violation is None else [violation])


def test_recover_refuses_and_keeps_everything_when_the_row_changes_between_the_locks(
    launcher: Any,
) -> None:
    w = launcher
    lease = retained(w)
    w.outside.unlink()
    owner_gone(w)
    acl_double(w)
    marker = row(w)["lease_retained"]
    inner = w.cw.native_scratch_leftovers

    def touching(snapshot: Any) -> Any:
        found = inner(snapshot)
        save_row(w, turns=99)  # another writer changes the row after the first lock
        return found

    w.monkeypatch.setattr(w.cw, "native_scratch_leftovers", touching)
    with pytest.raises(SystemExit, match="registry entry changed during recovery"):
        recover(w)
    assert lease.exists() and row(w)["lease_retained"] == marker


def test_recover_refuses_while_another_row_shares_the_worktree(launcher: Any) -> None:
    w = launcher
    lease = retained(w)
    w.outside.unlink()
    owner_gone(w)
    acl_double(w)
    data = w.cw.load()
    data["twin"] = {"status": "idle", "cwd": data["worker"]["cwd"]}
    w.cw.save(data)
    with pytest.raises(SystemExit, match="worktree is shared by worker twin"):
        recover(w)
    assert lease.exists() and "lease_retained" in row(w)


@pytest.mark.parametrize(
    "tamper,match",
    [
        ({"lease": "elsewhere.lock"}, "not this worktree's"),
        ({"owner": 1}, "names another launcher"),
        ({"session": "other"}, "does not bind this row"),
        ({"platform": "linux-x"}, "does not bind this row"),
        ({"reasons": []}, "does not bind this row"),
        ({"reasons": ["root"]}, "does not bind this row"),
    ],
)
def test_recover_refuses_a_marker_that_does_not_match_the_lease_or_the_row(
    launcher: Any, tamper: dict[str, Any], match: str
) -> None:
    w = launcher
    lease = retained(w)
    w.outside.unlink()
    owner_gone(w)
    acl_double(w)
    save_row(w, lease_retained={**row(w)["lease_retained"], **tamper})
    with pytest.raises(SystemExit, match=match):
        recover(w)
    assert lease.exists()


def test_recover_without_a_recorded_creation_time_treats_a_running_pid_as_alive(
    launcher: Any,
) -> None:
    w = launcher
    lease = retained(w)
    w.outside.unlink()
    acl_double(w)
    save_row(w, lease_retained={**row(w)["lease_retained"], "owner_created": None})
    with pytest.raises(SystemExit, match="not gone"):
        recover(w)
    assert lease.exists()


def test_a_row_without_a_marker_keeps_the_old_refusal(launcher: Any) -> None:
    w = launcher
    lease = retained(w)
    data = w.cw.load()
    data["worker"].pop("lease_retained")
    w.cw.save(data)
    with pytest.raises(SystemExit, match="no unverified owned tree"):
        recover(w)
    assert lease.exists()


def test_recover_refuses_when_the_lease_file_is_gone(launcher: Any) -> None:
    w = launcher
    lease = retained(w)
    lease.unlink()
    owner_gone(w)
    with pytest.raises(SystemExit, match="no retained worktree lease exists"):
        recover(w)
    assert "lease_retained" in row(w)


# --- workspace hooks teardown -----------------------------------------------------------------------------------


def test_the_hooks_file_a_launch_wrote_is_removed_at_teardown(agy_world: Any) -> None:
    w = agy_world
    hooks = agy.module("agy_hooks")
    policy = hooks.prepare(w.worker)
    target = w.cwd / ".agents/hooks.json"
    assert target.is_file()
    assert hooks.discard_workspace_hooks(w.cwd, policy) is True
    assert not target.exists() and not target.parent.exists()
    assert hooks.discard_workspace_hooks(w.cwd, policy) is False  # nothing left: not an error


def test_a_tracked_agents_folder_is_kept_when_the_hooks_file_goes(agy_world: Any) -> None:
    w = agy_world
    hooks = agy.module("agy_hooks")
    (w.cwd / ".agents").mkdir()
    (w.cwd / ".agents/ORCHESTRATION.md").write_text("x", encoding="utf8")
    policy = hooks.prepare(w.worker)
    assert hooks.discard_workspace_hooks(w.cwd, policy) is True
    assert (w.cwd / ".agents/ORCHESTRATION.md").is_file()


def test_a_changed_hooks_file_is_left_in_place_and_refused(agy_world: Any) -> None:
    w = agy_world
    hooks = agy.module("agy_hooks")
    policy = hooks.prepare(w.worker)
    target = w.cwd / ".agents/hooks.json"
    target.write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="changed after the host wrote it"):
        hooks.discard_workspace_hooks(w.cwd, policy)
    assert target.is_file()


def test_an_unrecorded_hooks_file_is_left_in_place_and_refused(agy_world: Any) -> None:
    w = agy_world
    hooks = agy.module("agy_hooks")
    (w.cwd / ".agents").mkdir()
    (w.cwd / ".agents/hooks.json").write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="not written by this launch"):
        hooks.discard_workspace_hooks(w.cwd, w.root / "never-prepared.json")
    assert (w.cwd / ".agents/hooks.json").is_file()
