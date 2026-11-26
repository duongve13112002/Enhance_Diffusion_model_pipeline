"""Decision 722 fix round 2: no recursive ACL write after a dev turn, plus the delta-review findings. Offline doubles
only; no agy, ACL tool, provider or live probe."""

from __future__ import annotations

import inspect
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from agy_stream_double import CONV, INSTALL, denied_step, step_event, stream_text
from test_agy_fix_round1 import lease_files, result_of
from test_agy_turn_check import has, tc, verify
from test_agy_turn_check import receipts as receipts
from test_agy_turn_check import tree as tree
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher
from test_worktree_acl import acl, synthetic_gitdir
from test_worktree_acl import acl_world as acl_world

BASE = "O:BAG:BAD:AI(A;;FA;;;BA)(A;;FA;;;SY)"
CAP_ACE = "A;;0x1200a0;;;S-1-15-3-1024-1"
PKG_ACE = "A;;0x1200a0;;;S-1-15-2-1-2"
USER_ACE = "A;;FA;;;S-1-5-21-1-2-3-1000"


def sddl_world(acl_world, outputs, *, saved=b"acl-bytes"):
    """A runner that answers the DACL reads in order and writes the `/save` file, recording every argv."""
    root, wt, cfg, calls, _ = acl_world
    reads = iter(outputs)

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[0] == cfg["powershell_command"]:
            return SimpleNamespace(returncode=0, stdout=next(reads))
        assert argv[0] == cfg["icacls_command"] and argv[2] == "/save" and len(argv) == 4
        if saved is not None:
            Path(argv[3]).write_bytes(saved)
        return SimpleNamespace(returncode=0, stdout="")

    return root, wt, cfg, calls, run


def residue_of(world, before_sddl, after_sddl, save_dir=".tmp/agy-acl-saves", **kw):
    root, wt, cfg, calls, run = sddl_world(world, [before_sddl, after_sddl], **kw)
    before = acl.root_aces(root, wt, cfg, runner=run, platform="win32")
    found = acl.residue(root, wt, cfg, before, save_dir, runner=run, platform="win32")
    return found, calls, wt


# --- class: every ACL write, delete or move after a dev turn -----------------------------------------------------------


def test_post_turn_inspection_reports_added_aces_and_saves_the_dacl_without_any_write(acl_world):
    found, calls, wt = residue_of(
        acl_world, BASE, BASE[:-1] + f")({CAP_ACE})({PKG_ACE})({USER_ACE})"
    )
    assert found["added"] == [CAP_ACE, PKG_ACE, USER_ACE]
    assert found["capability"] == [CAP_ACE, PKG_ACE]  # only the package and capability SID ranges
    saved = Path(found["saved"])
    assert saved.parent == wt / ".tmp/agy-acl-saves" and saved.read_bytes() == b"acl-bytes"
    flat = [a for argv in calls for a in argv]
    assert "/save" in flat
    assert not {"/reset", "/T", "/grant", "/deny", "/remove", "/setowner", "/inheritance"} & set(
        flat
    )
    assert not any(a.startswith(("/grant", "/deny", "/remove", "/inheritance")) for a in flat)


def test_post_turn_inspection_with_no_added_ace_writes_nothing(acl_world):
    found, calls, wt = residue_of(acl_world, BASE, BASE)
    assert found == {"added": [], "removed": [], "changed": [], "capability": [], "saved": None}
    assert not (wt / ".tmp/agy-acl-saves").exists()
    assert all(argv[0] != acl_world[2]["icacls_command"] for argv in calls)


def test_added_aces_are_a_multiset_difference_not_a_set_difference(acl_world):
    twice = BASE[:-1] + ")(A;;FA;;;BA)"  # one more copy of an ACE that already existed once
    found, _, _ = residue_of(acl_world, BASE, twice)
    assert found["added"] == ["A;;FA;;;BA"] and found["capability"] == []


def test_a_save_that_leaves_no_file_is_refused_not_trusted(acl_world):
    for saved in (None, b""):
        with pytest.raises(ValueError, match="icacls /save did not leave"):
            residue_of(acl_world, BASE, BASE[:-1] + f")({CAP_ACE})", saved=saved)


@pytest.mark.parametrize("bad", ["", "../x", "a/../b", "a\\b", "C:/x", "/abs", "a/./b", "a /b"])
def test_acl_save_directory_refuses_ambiguous_values(acl_world, bad):
    with pytest.raises(ValueError, match="relative directory"):
        residue_of(acl_world, BASE, BASE[:-1] + f")({CAP_ACE})", save_dir=bad)


def test_acl_save_directory_override_has_effect(acl_world):
    found, _, wt = residue_of(
        acl_world, BASE, BASE[:-1] + f")({CAP_ACE})", save_dir="elsewhere/acl"
    )
    assert Path(found["saved"]).parent == wt / "elsewhere/acl"


def test_post_turn_inspection_is_inert_off_windows_and_never_calls_a_tool(acl_world):
    root, wt, cfg, calls, run = acl_world
    assert acl.root_aces(root, wt, cfg, runner=run, platform="linux") is None
    assert acl.residue(root, wt, cfg, None, ".tmp/x", runner=run, platform="linux")["added"] == []
    assert calls == []


def test_unreadable_dacl_is_an_error_not_an_empty_list(acl_world):
    root, wt, cfg, _, _ = sddl_world(acl_world, ["not an sddl", "D:", ""])
    for _ in range(2):
        with pytest.raises(ValueError, match="DACL"):
            acl.root_aces(
                root, wt, cfg, runner=sddl_world(acl_world, ["not an sddl"])[4], platform="win32"
            )


def test_recursive_acl_writes_never_cross_a_hard_link_or_an_unreadable_folder(
    acl_world, monkeypatch
):
    root, wt, cfg, calls, run = acl_world
    (wt / "a.txt").write_text("x", encoding="utf8")
    os.link(wt / "a.txt", root / "outside.txt")
    with pytest.raises(ValueError, match="hard-linked descendant"):
        acl.check(root, wt, cfg, runner=run, platform="win32")
    assert not any(Path(argv[0]).name == "icacls.exe" for argv in calls)  # refused before any write
    (root / "outside.txt").unlink()

    def blind(top, followlinks=False, onerror=None):
        onerror(PermissionError("denied"))
        return iter(())

    monkeypatch.setattr(acl.os, "walk", blind)
    with pytest.raises(ValueError, match="unreadable descendant"):
        acl.registered(root, wt, cfg, run)


def test_run_agy_turn_has_no_recursive_acl_call_and_the_fixture_fails_one(launcher):
    w = launcher
    source = inspect.getsource(w.cw.run_agy_turn)
    assert "after=True" not in source and '"/reset"' not in source and "RESET_FLAGS" not in source
    assert w.invoke(*w.start) == 0
    assert w.events.count("acl-after") == 1 and w.events.count("acl-before") == 1
    # The fixture's `check` double raises on `after=True`; prove it would catch a regression.
    with pytest.raises(AssertionError, match="recursive ACL reset"):
        agy.module("worktree_acl").check(w.root, w.cwd, {}, after=True)


def test_added_aces_are_saved_warned_and_keep_the_lease_without_a_reset(launcher):
    w = launcher
    seen = []

    def found(root, cwd, policy, before, save_dir):
        seen.append(save_dir)
        w.events.append("acl-after")
        return {
            "added": [CAP_ACE, USER_ACE],
            "removed": [],
            "changed": [],
            "capability": [CAP_ACE],
            "saved": str(cwd / save_dir / "x.acl"),
        }

    w.monkeypatch.setattr(agy.module("worktree_acl"), "residue", found)
    assert w.invoke(*w.start) == 1
    text = result_of(w)
    assert text.startswith("INCOMPLETE") and "added 2 ACE(s)" in text
    assert "1 with a package or capability SID" in text and "DACL saved to" in text
    assert lease_files(w) and w.cw.load()["worker"]["status"] == "error incomplete"
    assert seen == [".tmp/agy-acl-saves"]


def test_acl_save_dir_profile_override_reaches_the_inspection(launcher):
    w = launcher
    w.cfg["runtime"]["turn_check"]["acl_save_dir"] = "custom/acl-saves"
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    seen = []

    def clean(root, cwd, policy, before, save_dir):
        seen.append(save_dir)
        return {"added": [], "removed": [], "changed": [], "capability": [], "saved": None}

    w.monkeypatch.setattr(agy.module("worktree_acl"), "residue", clean)
    assert w.invoke(*w.start) == 0
    assert seen == ["custom/acl-saves"]


@pytest.mark.parametrize(
    "bad", [None, "", 5, True, "../x", "a\\b", "C:/x", "/abs", ".git/x", ".secrets", "a/.claude"]
)
def test_acl_save_dir_refuses_missing_and_ambiguous_or_protected_values(agy_world, bad):
    rt = json.loads(json.dumps(agy_world.ax["config"]["runtime"]))
    rt["turn_check"]["acl_save_dir"] = bad
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)
    del rt["turn_check"]["acl_save_dir"]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(rt)


# --- N1: a .secrets folder in the worktree keeps the tree unverified -----------------------------------------------------


def test_secrets_folder_created_in_the_worktree_by_a_turn_keeps_the_lease(launcher):
    w = launcher
    inner = w.cw.launch_turn

    def plant(name, worker, command, env, log, timeout, **kwargs):
        rc = inner(name, worker, command, env, log, timeout, **kwargs)
        (Path(worker["agy"]["scratch"]) / ".SECRETS").mkdir()
        return rc

    w.monkeypatch.setattr(w.cw, "launch_turn", plant)
    assert w.invoke(*w.start) == 1
    assert "acl-after" not in w.events and lease_files(w)
    assert "unscanned secrets directory" in result_of(w)


# --- N2: the head caps are configured before anything that can raise ----------------------------------------------------


def test_review_guard_failure_after_the_caps_still_writes_a_result_and_updates_the_registry(
    launcher,
):
    w = launcher
    tcm = agy.module("agy_turn_check")
    w.monkeypatch.setattr(tcm, "HEAD", {})  # a fresh launcher process: nothing configured yet

    def refuse():
        raise ValueError("foreign module")

    w.monkeypatch.setattr(tcm, "review_guard", refuse)
    assert w.invoke(*w.start) == 1
    assert result_of(w).startswith("INCOMPLETE") and "foreign module" in result_of(w)
    assert w.cw.load()["worker"]["status"] == "error incomplete"
    assert "turn" not in w.events and not lease_files(w)


def test_unconfigured_head_falls_back_to_plain_text_instead_of_crashing(launcher):
    w = launcher
    tcm = agy.module("agy_turn_check")
    w.monkeypatch.setattr(tcm, "HEAD", {})

    def refuse(*args):
        raise RuntimeError("caps refused")

    w.monkeypatch.setattr(tcm, "configure_head", refuse)
    assert w.invoke(*w.start) == 1
    assert result_of(w).startswith("INCOMPLETE: ") and "caps refused" in result_of(w)


# --- N5: the link findings in the head obey head_items -----------------------------------------------------------------


def test_link_findings_in_the_head_are_capped_by_head_items(launcher):
    w = launcher
    w.cfg["runtime"]["turn_check"]["head_items"] = 2
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    tcm = agy.module("agy_turn_check")
    w.monkeypatch.setattr(
        tcm, "link_scan", lambda cwd, limit: ["found-1", "found-2", "found-3", "found-4"]
    )
    assert w.invoke(*w.start) == 1
    line = next(x for x in result_of(w).split("\n") if "found-1" in x)
    assert "found-2" in line and "found-3" not in line


# --- N6: no evidence from a turn that never ran; denied_actions shape ------------------------------------------------------


def test_baseline_refusal_takes_no_second_snapshot_and_adds_no_noise(launcher):
    w = launcher
    (w.cwd / "a.txt").write_text("x", encoding="utf8")
    os.link(w.cwd / "a.txt", w.root / "outside.txt")
    w.monkeypatch.setattr(
        w.cw, "agy_turn_evidence", lambda *a, **k: pytest.fail("evidence for a turn that never ran")
    )
    assert w.invoke(*w.start) == 1
    text = result_of(w)
    # The pre-launch scan now refuses the linked tree first; the tree-diff baseline refusal stays covered
    # by test_baseline_over_the_limit_is_refused_before_launch.
    assert (
        "AGY_WORKTREE_NOT_PLAIN" in text and "result events" not in text and "exit code" not in text
    )


def rec(**over):
    base = {
        "event": "PreToolUse", "install_id": INSTALL, "conversation_id": CONV, "step": 1, "call_id": "c1",
        "tool": "write_file", "args": {"TargetFile": "a", "CodeContent": "b"}, "decision": "deny", "reason": "policy:dir_target",
    }  # fmt: skip
    return {**base, **over}


def test_denied_action_entries_need_a_dict_args_and_args_none_matches_nothing():
    entry = {"tool": "write_file"}
    assert (
        tc.unmatched_denied_actions([entry], [rec(args=None)]) == 1
    )  # a missing args never equals args=None
    assert (
        tc.unmatched_denied_actions([{"tool": "write_file", "args": None}], [rec(args=None)]) == 1
    )
    assert (
        tc.unmatched_denied_actions([{"tool": "write_file", "args": rec()["args"]}], [rec()]) == 0
    )
    assert tc.unmatched_denied_actions([{"tool": "write_file", "args": []}], [rec(args=[])]) == 1


# --- N4: a sandbox bypass request is protected whatever deny code the hook wrote -----------------------------------------


@pytest.mark.parametrize("code", ["malformed_call", "tool_not_allowed", "dir_target"])
def test_bypass_sandbox_on_a_denied_error_step_is_protected(receipts, code):
    args = {"CommandLine": "x", "BypassSandbox": True}
    step = denied_step(receipts, 1, "run_command", args, f"policy:{code}")
    verdict = verify(receipts, stream_text([step]))
    assert has(verdict, "asked to bypass the sandbox") and verdict["extra_protected"] >= 1
    assert has(verdict, "protected denial")
    ok = receipts.parent / "falsy"
    ok.mkdir()
    args = {"CommandLine": "x", "BypassSandbox": False}
    verdict = verify(ok, stream_text([denied_step(ok, 1, "run_command", args, f"policy:{code}")]))
    assert not has(verdict, "bypass")


# --- N3: package stores executed after an install are compared; tool caches are a stated residual ----------------------


def test_committed_profile_compares_the_package_stores_and_keeps_save_dir_out_of_protected_names():
    committed = json.loads(
        (Path(__file__).resolve().parents[1] / "agy_profiles.json").read_text("utf8")
    )
    check = committed["runtime"]["turn_check"]
    for store in ("frontend/node_modules", "frontend/.pnpm-store", "wheelhouse"):
        assert store in check["metadata_roots"], store
    assert check["acl_save_dir"] == ".tmp/agy-acl-saves"


# --- D1 and D3: the two surviving mutants of the delta review ---------------------------------------------------------------


def make_dir_link(target: Path, link: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:  # no symlink privilege: a junction is the same reparse-point class on Windows
        pytest.importorskip("_winapi").CreateJunction(str(target), str(link))


def test_junction_at_a_metadata_root_with_an_identical_listing_is_still_seen(tree, tmp_path):
    twin = tmp_path / "venv-twin"
    shutil.copytree(
        tree.root / ".venv", twin
    )  # same names, sizes and mtimes: only the link itself differs
    before = tree.snap()
    shutil.move(str(tree.root / ".venv"), str(tmp_path / "venv-moved"))
    make_dir_link(twin, tree.root / ".venv")
    assert tc.diff_snapshots(before, tree.snap(), readonly_paths=None)


def test_link_scan_reports_a_worktree_root_that_is_itself_a_link(tree, tmp_path):
    alias = tmp_path / "alias"
    make_dir_link(tree.cwd, alias)
    assert any("worktree root" in f for f in tc.link_scan(alias, 10000))
    assert not any("worktree root" in f for f in tc.link_scan(tree.cwd, 10000))


def test_step_event_helper_still_builds_a_done_step():
    assert step_event(1, "read_file", {"AbsolutePath": "x"})["step_update"]["state"] == "DONE"
    assert synthetic_gitdir is not None
