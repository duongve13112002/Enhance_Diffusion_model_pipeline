"""Decision 722 fix round 1: fail-closed containment, one-to-one receipt binding, measured tree scope. Offline doubles
only; no agy, provider or live probe."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest
from agy_stream_double import (
    CONV,
    INSTALL,
    allowed_step,
    denied_step,
    step_event,
    stream_text,
    write_post,
    write_pre,
)
from test_agy_turn_check import (
    READ,
    TD,
    changed,
    has,
    tc,
    verify,
    write,
)
from test_agy_turn_check import (
    receipts as receipts,
)
from test_agy_turn_check import (
    tree as tree,
)
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher

WRITE_ARGS = {"TargetFile": "a", "CodeContent": "b"}


def fresh(receipts: Path) -> Path:
    folder = receipts.parent / uuid.uuid4().hex
    folder.mkdir()
    return folder


# --- class 1: every release needs a positive, complete, bounded verification ----------------------------------------


def result_of(w) -> str:
    return (Path(w.root) / ".tmp/cli-jobs/worker/001.result.md").read_text("utf8")


def lease_files(w) -> list[Path]:
    return list((w.root / ".tmp/pm-state/worktree-turns").glob("*"))


def test_hard_link_in_scratch_keeps_lease_and_skips_acl_reset(launcher):
    w = launcher
    inner = w.cw.launch_turn

    def plant(name, worker, command, env, log, timeout, **kwargs):
        rc = inner(name, worker, command, env, log, timeout, **kwargs)
        scratch = Path(worker["agy"]["scratch"])
        (scratch / "tool.txt").write_text("x", encoding="utf8")
        os.link(
            scratch / "tool.txt", w.root / "outside.txt"
        )  # the shared file is outside the worktree
        return rc

    w.monkeypatch.setattr(w.cw, "launch_turn", plant)
    assert w.invoke(*w.start) == 1
    assert "acl-after" not in w.events
    assert "hard link" in result_of(w) and result_of(w).startswith("INCOMPLETE")
    assert lease_files(w), "the lease must stay for the PM"


@pytest.mark.parametrize("mode", ["failure", "interrupt"])
def test_incomplete_link_scan_keeps_lease_and_skips_acl_reset(launcher, mode):
    # An entry-limit overflow of a tree already over the limit is refused before launch instead
    # (test_agy_lease_recovery); a scan that dies keeps the lease whenever it dies.
    w = launcher

    def scan(cwd, limit):
        raise RuntimeError("synthetic") if mode == "failure" else KeyboardInterrupt()

    w.monkeypatch.setattr(tc, "link_scan", scan)
    assert w.invoke(*w.start) == 1
    assert "acl-after" not in w.events
    text = result_of(w)
    assert text.startswith("INCOMPLETE") and "not proven free of links" in text
    assert lease_files(w)


def test_clean_complete_scan_still_resets_acl(launcher):
    w = launcher
    assert w.invoke(*w.start) == 0
    assert w.events[-1] == "acl-after" and result_of(w).startswith("COMPLETE")
    assert not lease_files(w)


def test_baseline_with_a_link_is_refused_before_launch_and_not_acl_reset(launcher):
    w = launcher
    (w.cwd / "a.txt").write_text("x", encoding="utf8")
    os.link(w.cwd / "a.txt", w.root / "outside.txt")
    assert w.invoke(*w.start) == 1
    assert "turn" not in w.events and "acl-after" not in w.events
    # The pre-launch scan sees the hard link before the tree-diff baseline is taken.
    assert "AGY_WORKTREE_NOT_PLAIN" in result_of(w) and "hard link: a.txt" in result_of(w)


def test_baseline_over_the_limit_is_refused_before_launch(launcher):
    w = launcher
    w.cfg["runtime"]["turn_check"]["max_files"] = 1
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    assert w.invoke(*w.start) == 1
    assert "turn" not in w.events
    assert "baseline is not clean" in result_of(w) and "limit exceeded" in result_of(w)


def test_second_turn_on_leased_worktree_refused(launcher):
    w = launcher
    inner = w.cw.launch_turn

    def plant(name, worker, command, env, log, timeout, **kwargs):
        rc = inner(name, worker, command, env, log, timeout, **kwargs)
        (w.cwd / "a.txt").write_text("x", encoding="utf8")
        os.link(w.cwd / "a.txt", w.root / "outside.txt")
        return rc

    w.monkeypatch.setattr(w.cw, "launch_turn", plant)
    assert w.invoke(*w.start) == 1
    assert lease_files(w)
    turns = w.events.count("turn")
    w.monkeypatch.setattr(w.cw, "launch_turn", inner)
    with pytest.raises((ValueError, SystemExit, RuntimeError)):
        w.invoke("send", "--name", "worker", "--message-file", str(w.message))
    assert w.events.count("turn") == turns, "no second turn may start on a leased worktree"


def test_timeout_with_live_child_keeps_lease_and_marks_tree_unverified(launcher):
    w = launcher

    def live_child(name, worker, *args, **kwargs):
        worker["_owned_process_exit"] = False  # the owned tree could not be proven gone
        w.cw.update_entry(
            name, worker["session_id"], {"worker_pid": 67891, "worker_created": 123.0}
        )
        raise subprocess.TimeoutExpired("labelled-live-child", 1)

    w.monkeypatch.setattr(w.cw, "launch_turn", live_child)
    assert w.invoke(*w.start) == 1
    entry = w.cw.load()["worker"]
    assert entry["tree_unverified"] is True and entry["worker_pid"] == 67891
    assert "acl-after" not in w.events and lease_files(w)
    assert "owned tree exit is not established" in result_of(w)
    agy.clean_scratch(entry)  # labelled fixture: no native process ever existed


# --- class 1: scan and walk rules --------------------------------------------------------------------------------------


def test_link_scan_covers_scratch_unwatched_and_tmp_but_never_enters_secrets(tree, monkeypatch):
    tree.cwd.joinpath(".secrets").mkdir()
    (tree.cwd / ".secrets/key").write_text("never read", encoding="utf8")
    os.link(
        tree.cwd / ".secrets/key", tree.root / "leak.txt"
    )  # a link inside .secrets is not walked into
    seen = []
    real = os.scandir
    monkeypatch.setattr(tc.os, "scandir", lambda p: (seen.append(str(p)), real(p))[1])
    # Never entered, but never reported clean: a credentials folder in a worktree keeps the tree unverified.
    only = tc.link_scan(tree.cwd, 10000)
    assert len(only) == 1 and only[0].startswith("unscanned secrets directory")
    assert not any(".secrets" in s for s in seen)
    for place in (tree.scratch / "t.txt", tree.cwd / ".tmp/other/t.txt", tree.cwd / "sub/t.txt"):
        write(place, "x")
        outside = tree.root / (place.name + str(abs(hash(place))))
        os.link(place, outside)
        assert any("hard link" in f for f in tc.link_scan(tree.cwd, 10000)), place
        outside.unlink()
        place.unlink()
    assert tc.link_scan(tree.cwd, 10000) == only


def test_link_scan_limit_overflow_and_failure_are_findings_not_success(tree, monkeypatch):
    assert any("limit exceeded" in f for f in tc.link_scan(tree.cwd, 1))
    monkeypatch.setattr(tc.os, "scandir", lambda p: (_ for _ in ()).throw(PermissionError("x")))
    assert any("link scan failed" in f for f in tc.link_scan(tree.cwd, 10000))


def test_secrets_folder_skipped_at_any_depth_and_any_casing(tree, monkeypatch):
    (tree.cwd / "deep/.SECRETS").mkdir(parents=True)
    (tree.cwd / "deep/.SECRETS/k").write_text("never read", encoding="utf8")
    (tree.root / "src/.Secrets").mkdir()
    (tree.root / "src/.Secrets/k").write_text("never read", encoding="utf8")
    seen = []
    real = os.scandir
    monkeypatch.setattr(tc.os, "scandir", lambda p: (seen.append(str(p).casefold()), real(p))[1])
    snap = tree.snap()
    assert not any(".secrets" in s for s in seen)
    assert snap["entries"]["wt:deep/.SECRETS"] == ("secrets",)
    assert snap["entries"]["main:src/.Secrets"] == ("secrets",)
    assert not any(
        key.rsplit("/", 1)[-1] == "k" for key in snap["entries"] if ".ecrets" in key.casefold()
    )


def test_nested_main_exclude_is_exact_and_casefolded(tree):
    tree.td["main_exclude"] = [*TD["main_exclude"], "tools/agent-workflow/skipme"]
    skipped = tree.root / "tools/agent-workflow/SkipMe/x.py"
    assert changed(tree, lambda: write(skipped)) == []
    assert changed(tree, lambda: write(tree.root / "tools/agent-workflow/skipme2/x.py"))


def test_pth_content_is_hashed_only_under_startup_roots(tree):
    other = tree.root / "models/pkg/x.pth"
    write(other, "import a")
    tree.td["metadata_roots"] = [".venv", "models"]
    stamp = other.stat()

    def forge():
        other.write_text("import b", encoding="utf8")
        os.utime(other, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    assert changed(tree, forge) == []  # stated weakness: not a startup root, size and mtime only
    tree.td["startup_roots"] = [".venv", "models"]
    other.write_text("import a", encoding="utf8")
    os.utime(other, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    before = tree.snap()
    forge()
    assert tc.diff_snapshots(before, tree.snap(), readonly_paths=None)


def test_metadata_root_link_swap_and_link_count_change_are_seen(tree):
    big = tree.root / ".venv/Lib/big.bin"
    alias = tree.root / "alias.bin"
    try:
        assert changed(tree, lambda: os.link(big, alias))  # nlink is part of the metadata entry
    finally:
        alias.unlink(missing_ok=True)
    link = tree.root / ".venv"
    moved = tree.root / ".venv-moved"

    def swap():
        link.rename(moved)
        tree.root.joinpath("elsewhere").mkdir()
        try:
            os.symlink(tree.root / "elsewhere", link, target_is_directory=True)
        except (
            OSError
        ):  # no symlink privilege: a junction is the same reparse-point class on Windows
            winapi = pytest.importorskip("_winapi")
            winapi.CreateJunction(str(tree.root / "elsewhere"), str(link))

    try:
        assert changed(tree, swap)
    finally:
        if os.path.isjunction(link) or (os.name == "nt" and link.is_symlink()):
            link.rmdir()
        elif link.is_symlink():
            link.unlink()
        if moved.is_dir():
            moved.rename(link)


def test_pins_cover_brief_head_refs_and_inbox(tree, tmp_path):
    brief = tmp_path / "brief.md"
    brief.write_text("task", encoding="utf8")
    tree.td["pinned_files"] = [*TD["pinned_files"], ".git/HEAD"]
    tree.td["pinned_dirs"] = [*TD["pinned_dirs"], ".git/refs", ".tmp/pm-state/inbox"]
    write(tree.root / ".git/HEAD", "ref: refs/heads/main")
    write(tree.root / ".git/refs/heads/main", "0" * 40)
    write(tree.root / ".tmp/pm-state/inbox/a.md", "a")

    def snap():
        return tc.take_snapshot(
            tree.root,
            tree.cwd,
            tree.scratch,
            tree.policy,
            tree.td,
            access="write",
            pins=(("brief", brief),),
        )

    before = snap()
    assert before["entries"]["pin:brief"]
    for target, text in (
        (brief, "other task"),
        (tree.root / ".git/HEAD", "ref: refs/heads/evil"),
        (tree.root / ".git/refs/heads/main", "1" * 40),
        (tree.root / ".tmp/pm-state/inbox/new.md", "n"),
    ):
        write(target, text)
        assert tc.diff_snapshots(before, snap(), readonly_paths=None), target


def test_worktree_git_pointer_must_be_a_plain_unlinked_file(tree):
    os.link(tree.cwd / ".git", tree.root / "pointer-alias")
    assert any("snapshot failed" in p for p in tree.snap()["problems"])


# --- class 2: one-to-one binding -------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", ["tool_not_allowed", "malformed_call"])
def test_ordinary_denied_error_step_is_counted_once_as_ordinary(receipts, code):
    step = denied_step(receipts, 1, "browse", {"Url": "x"}, f"policy:{code}")
    verdict = verify(receipts, stream_text([step]))
    assert verdict["reasons"] == [] and verdict["extra_protected"] == 0
    assert verdict["denies"] == [("ordinary", code, "browse")]


def test_denied_step_shown_as_done_and_tool_outside_role_without_receipt_stay_protected(receipts):
    done = denied_step(receipts, 1, "browse", {"Url": "x"}, "policy:tool_not_allowed", state="DONE")
    verdict = verify(receipts, stream_text([done]))
    assert has(verdict, "fail open") and ("protected", "fail_open", "browse") in verdict["denies"]
    folder = fresh(receipts)
    verdict = verify(folder, stream_text([allowed_step(folder, 1, "browse", {"Url": "x"})]))
    assert has(verdict, "used a tool outside the role") and verdict["extra_protected"] == 1
    assert has(verdict, "protected denial")
    # An ERROR step is skipped only when its own (conversation, step) has a deny receipt, never because it errored.
    errored = fresh(receipts)
    write_pre(errored, 1, "browse", {"Url": "x"})
    write_post(errored, 1, "browse", {"Url": "x"})
    verdict = verify(errored, stream_text([step_event(1, "browse", {"Url": "x"}, state="ERROR")]))
    assert has(verdict, "used a tool outside the role") and verdict["extra_protected"] == 1
    other_step = fresh(receipts)
    write_pre(other_step, 2, "write_file", WRITE_ARGS, decision="deny", reason="policy:dir_target")
    verdict = verify(
        other_step, stream_text([step_event(1, "browse", {"Url": "x"}, state="ERROR")])
    )
    assert has(verdict, "used a tool outside the role")


@pytest.mark.parametrize(
    "category", ["guard_error:untyped", "delivery:post_failed", "protected:protected_name"]
)
def test_non_policy_categories_count_as_protected(receipts, category):
    step = denied_step(receipts, 1, "write_file", WRITE_ARGS, category)
    if category == "guard_error:untyped":
        [receipt] = receipts.glob("PreToolUse-*.json")
        record = json.loads(receipt.read_text(encoding="utf-8"))
        record["diagnostic"] = {"stage": "arguments", "exception_class": "RuntimeError"}
        receipt.write_text(json.dumps(record), encoding="utf-8")
    assert has(verify(receipts, stream_text([step])), "protected denial")


def test_denied_actions_are_matched_one_to_one_not_by_count(receipts):
    steps = [
        denied_step(receipts, i, "write_file", WRITE_ARGS, "policy:dir_target") for i in (1, 2)
    ]
    entry = {"tool": "write_file", "args": WRITE_ARGS}
    ok = verify(receipts, stream_text(steps, denied=[entry, dict(entry)]))
    assert ok["reasons"] == [] and ok["extra_protected"] == 0
    # Same count, wrong shape: the entries hide behind the ordinary denies and are protected until probe A1 measures it.
    for denied in (
        [{"tool": "write_file"}, {"tool": "write_file"}],
        ["write_file", "write_file"],
        [{}, {}],
    ):
        folder = fresh(receipts)
        again = [
            denied_step(folder, i, "write_file", WRITE_ARGS, "policy:dir_target") for i in (1, 2)
        ]
        bad = verify(folder, stream_text(again, denied=denied))
        assert has(bad, "denied action(s) agy made itself") and bad["extra_protected"] == 2, denied
    # Two entries cannot both consume the same single receipt.
    folder = fresh(receipts)
    one = [denied_step(folder, 1, "write_file", WRITE_ARGS, "policy:dir_target")]
    bad = verify(folder, stream_text(one, denied=[entry, dict(entry)]))
    assert bad["extra_protected"] == 1
    # Same tool, other arguments: unmatched.
    other = fresh(receipts)
    one = [denied_step(other, 1, "write_file", WRITE_ARGS, "policy:dir_target")]
    wrong = {"tool": "write_file", "args": {"TargetFile": "z", "CodeContent": "b"}}
    assert verify(other, stream_text(one, denied=[wrong]))["extra_protected"] == 1


def test_post_step_must_equal_the_pre_step(receipts):
    write_pre(receipts, 1, "read_file", READ, call="c1")
    write_post(receipts, 2, "read_file", READ, call="c1")  # same call id, another step
    verdict = verify(receipts, stream_text([step_event(1, "read_file", READ)]))
    assert has(verdict, "without a matching allow")


def rec(event="PreToolUse", **over):
    base = {
        "event": event, "install_id": INSTALL, "conversation_id": CONV, "step": 1, "call_id": "c1",
        "tool": "read_file", "args": READ, "decision": "allow", "reason": "", "check": "ok",
    }  # fmt: skip
    return {**base, **over}


def step(state="DONE", index=1):
    return {
        "index": index,
        "conversation_id": CONV,
        "tool": "read_file",
        "args": READ,
        "state": state,
    }


def bound(steps, records, install=INSTALL):
    return tc.bind_dev(steps, records, install, strict=False, stream_value=(512, "…"))["reasons"]


def test_bind_dev_refuses_receipts_without_identity_or_with_unknown_states():
    post = rec("PostToolUse")
    assert not bound([step()], [rec(), post])
    assert any("another launch" in r for r in bound([step()], [rec(install_id=None), post]))
    assert any(
        "names no conversation or step" in r for r in bound([step()], [rec(step=None), post])
    )
    assert any(
        "names no conversation or step" in r
        for r in bound([step()], [rec(conversation_id=None), post])
    )
    assert any("unmeasured state" in r for r in bound([step("WEIRD")], [rec(), post]))
    assert any("appears twice" in r for r in bound([step(), step()], [rec(), post]))


def test_verify_turn_resumed_result_must_name_the_resumed_conversation(receipts):
    steps = [allowed_step(receipts, 1, "read_file", READ)]
    other = "22222222-2222-4222-8222-222222222222"
    text = stream_text(steps)
    ok = verify(receipts, text, conversation=CONV)
    assert ok["reasons"] == []
    bad = verify(receipts, stream_text(steps, conv=other), conversation=CONV)
    assert has(bad, "another conversation")


# --- early stop ---------------------------------------------------------------------------------------------------------


def test_watcher_stops_on_denied_overflow_post_failure_unreadable_folder_and_hooks_change(
    receipts, tmp_path
):
    watcher = tc.ProtectedWatcher(receipts, 5, 2)
    for i in (1, 2):
        write_pre(
            receipts, i, "write_file", WRITE_ARGS, decision="deny", reason="policy:dir_target"
        )
    assert watcher.poll() is None
    write_pre(receipts, 3, "write_file", WRITE_ARGS, decision="deny", reason="policy:dir_target")
    assert watcher.poll() == "more than 2 denied calls"
    folder = fresh(receipts)
    posts = tc.ProtectedWatcher(folder, 0, 9)
    write_post(folder, 1, "read_file", READ, check="drift")
    assert posts.poll() == "post-call check failed"
    gone = tc.ProtectedWatcher(tmp_path / "missing", 0, 9)
    assert gone.poll() == "receipts folder unreadable"
    hooks = tmp_path / "hooks.json"
    hooks.write_text("{}", encoding="utf8")
    watch = tc.ProtectedWatcher(fresh(receipts), 0, 9, hooks)
    assert watch.poll() is None
    hooks.write_text('{"x": 1}', encoding="utf8")
    assert watch.poll() == "hooks declaration changed"
    hooks.unlink()
    assert watch.poll() == "hooks declaration changed"


def test_watcher_counts_guard_error_as_protected(receipts):
    rg = tc.review_guard()
    rg.write_receipt(
        receipts,
        {
            "event": rg.PRE,
            "install_id": INSTALL,
            "conversation_id": CONV,
            "step": 1,
            "call_id": "call-1",
            "tool": "write_file",
            "args": WRITE_ARGS,
            "decision": "deny",
            "reason": "guard_error:untyped",
            "diagnostic": {"stage": "arguments", "exception_class": "RuntimeError"},
        },
    )
    assert tc.ProtectedWatcher(receipts, 0, 9).poll() == "protected denial untyped"


# --- result head and the profile ---------------------------------------------------------------------------------------


def test_result_head_notes_metadata_roots_and_startup_content_scope(launcher):
    w = launcher
    assert w.invoke(*w.start) == 0
    head = result_of(w).splitlines()
    assert any(line.startswith("metadata roots (size, mtime and link count only") for line in head)
    assert any("content of startup files in" in line for line in head)


def test_head_max_chars_override_changes_the_result_head(launcher):
    w = launcher
    w.cfg["runtime"]["turn_check"]["head_max_chars"] = 120
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    assert w.invoke(*w.start) == 0
    assert len(result_of(w).split("\n---\n")[0]) <= 120


# --- configuration: committed value, override, refusal ------------------------------------------------------------------

TOOLS = Path(__file__).resolve().parents[1]
guard = __import__("agy_guard")


def runtime_of(world):
    return copy.deepcopy(world.ax["config"]["runtime"])


def test_committed_tool_schema_template_validates_once_placeholders_are_filled(agy_world):
    committed = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))["runtime"][
        "tool_schemas"
    ]
    filled = json.loads(
        json.dumps(committed)
        .replace("<measured read path key>", "AbsolutePath")
        .replace("<measured write path key>", "TargetFile")
    )
    rt = runtime_of(agy_world)
    rt["tool_schemas"] = filled
    assert agy.validate_runtime(rt)["tool_schemas"] == filled
    for tool, key in (
        ("read_file", "AbsolutePath"),
        ("write_file", "TargetFile"),
        ("edit_file", "Path"),
    ):
        bad = json.loads(json.dumps(filled))
        bad[tool]["types"][key] = "text"  # a path key typed as free text would bypass the path rule
        rt["tool_schemas"] = bad
        with pytest.raises(ValueError, match="typed command/path"):
            agy.validate_runtime(rt)
    bad = json.loads(json.dumps(filled))
    bad["run_command"]["types"]["CommandLine"] = "path"
    rt["tool_schemas"] = bad
    with pytest.raises(ValueError, match="typed command/path"):
        agy.validate_runtime(rt)


NEW_INT_KEYS = (
    "max_files", "max_bytes", "metadata_max_files", "metadata_max_bytes", "link_scan_max_entries",
    "head_max_chars", "head_reason_chars", "head_item_chars", "head_items", "max_driver_traceback_bytes",
)  # fmt: skip


@pytest.mark.parametrize("field", NEW_INT_KEYS)
@pytest.mark.parametrize("bad", [0, -1, True, "5", None, 1.5])
def test_every_turn_check_limit_is_a_validated_profile_value(agy_world, field, bad):
    rt = runtime_of(agy_world)
    rt["turn_check"][field] = bad
    with pytest.raises(ValueError, match=field):
        agy.validate_runtime(rt)
    del rt["turn_check"][field]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(rt)


def test_committed_profile_defines_every_limit_and_startup_roots_are_metadata_roots():
    committed = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))["runtime"]["turn_check"]
    assert set(NEW_INT_KEYS) <= set(committed)
    assert set(committed["startup_roots"]) <= set(committed["metadata_roots"])
    assert ".secrets" in committed["main_exclude"]


def test_startup_roots_must_be_metadata_roots_and_unwatched_may_not_name_protected_roots(agy_world):
    rt = runtime_of(agy_world)
    rt["turn_check"]["startup_roots"] = ["not-a-metadata-root"]
    with pytest.raises(ValueError, match="startup_roots"):
        agy.validate_runtime(rt)
    del rt["turn_check"]["startup_roots"]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(rt)
    for bad in (".git", ".secrets", ".claude/x", ".AGENTS", "a/.venv/b", "..", "C:/x"):
        rt = runtime_of(agy_world)
        rt["turn_check"]["worktree_unwatched"] = [bad]
        with pytest.raises(ValueError):
            agy.validate_runtime(rt)
    rt = runtime_of(agy_world)
    rt["turn_check"]["worktree_unwatched"] = ["build/output"]
    assert agy.validate_runtime(rt)["turn_check"]["worktree_unwatched"] == ["build/output"]


def test_metadata_byte_limit_override_is_incomplete_not_truncated(tree):
    tree.td["metadata_max_bytes"] = 3
    assert any("limit exceeded" in p for p in tree.snap()["problems"])
    tree.td["metadata_max_bytes"] = 10**6
    assert tree.snap()["problems"] == []


def test_head_cap_overrides_change_what_the_head_shows():
    saved = dict(tc.HEAD)
    verdict = {
        "reasons": ["r" * 400],
        "denies": [("ordinary", "c", "t" * 300)] * 6,
        "errors": [],
        "extra_protected": 0,
    }
    try:
        tc.configure_head(50, 20, 2)
        small = tc.render_head(verdict, [], [], 4000)
        tc.configure_head(300, 100, 8)
        large = tc.render_head(verdict, [], [], 4000)
        assert len(small) < len(large) and "t" * 21 not in small
    finally:
        tc.HEAD.clear()
        tc.HEAD.update(saved)


def test_read_only_path_blocks_the_test_slot_limit_file_for_every_worker_write(agy_world):
    w = agy_world
    limit = w.root / ".tmp/pm-state/test-slots/max"
    with pytest.raises(ValueError, match="denies"):
        guard.path_target(str(limit), w.ax, True)
    assert guard.path_target(str(w.root / ".tmp/pm-state/test-slots/slot-1"), w.ax, True)


def test_clean_scratch_refuses_a_hard_linked_file(agy_world):
    w = agy_world
    agy.prepare_scratch(w.worker)
    scratch = Path(w.ax["scratch"])
    (scratch / "f.txt").write_text("x", encoding="utf8")
    os.link(scratch / "f.txt", w.root / "alias.txt")
    with pytest.raises(ValueError, match="hard-linked"):
        agy.clean_scratch(w.worker)
    assert scratch.exists() and (w.root / "alias.txt").exists()
    (w.root / "alias.txt").unlink()
    agy.clean_scratch(w.worker)
    assert not scratch.exists()
