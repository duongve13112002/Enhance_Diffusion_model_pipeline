"""Decision 722 fix round 3: the post-turn descriptor comparison covers owner, group, DACL flags, removed, added and
reordered ACEs and the SACL tail, fails closed on an unparsable descriptor, and every guard of the save path has a test.
Offline doubles only; no agy, ACL tool, provider or live probe."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from test_agy_fix_round1 import lease_files, result_of
from test_agy_fix_round2 import (
    BASE,
    CAP_ACE,
    acl,
    agy,
    make_dir_link,
    residue_of,
    sddl_world,
)
from test_agy_fix_round2 import acl_world as acl_world
from test_agy_fix_round2 import agy_world as agy_world
from test_agy_fix_round2 import launcher as launcher

PM_SID = "S-1-5-21-1-2-3-1000"
AGY_SID = "S-1-5-21-1-2-3-2000"
FULL = f"O:BAG:SYD:PAI(A;OICI;FA;;;BA)(A;OICI;FA;;;{PM_SID})(A;OICI;0x1301bf;;;{AGY_SID})"


def changes(world, before, after):
    found, calls, wt = residue_of(world, before, after)
    return found, calls, wt


def test_the_reviewed_probe_removed_ace_blocked_inheritance_and_owner_change_is_residue(acl_world):
    after = f"O:{AGY_SID}G:SYD:P(A;OICI;FA;;;BA)(A;OICI;0x1301bf;;;{AGY_SID})"
    found, calls, _ = changes(acl_world, FULL, after)
    assert found["added"] == [] and found["removed"] == [f"A;OICI;FA;;;{PM_SID}"]
    assert {c.split(":")[0] for c in found["changed"]} == {"owner", "flags"}
    assert found["saved"] is not None and any("/save" in argv for argv in calls)


def test_a_removed_ace_alone_is_residue(acl_world):
    found, _, _ = changes(acl_world, FULL, FULL.replace(f"(A;OICI;FA;;;{PM_SID})", ""))
    assert found["added"] == [] and found["removed"] == [f"A;OICI;FA;;;{PM_SID}"]
    assert found["changed"] == [] and found["saved"] is not None


@pytest.mark.parametrize(
    "after, field",
    [
        (FULL.replace("PAI", "P"), "flags"),  # inheritance blocked
        (FULL.replace("PAI", "PAIAR"), "flags"),
        (FULL.replace("O:BA", f"O:{AGY_SID}"), "owner"),
        (FULL.replace("G:SY", "G:BA"), "group"),
        (FULL + "S:(AU;SA;FA;;;WD)", "sacl"),
    ],
)
def test_each_descriptor_field_change_alone_is_residue(acl_world, after, field):
    found, _, _ = changes(acl_world, FULL, after)
    assert found["added"] == [] and found["removed"] == []
    assert [c.split(":")[0] for c in found["changed"]] == [field]
    assert found["saved"] is not None


def test_a_reordered_dacl_is_residue(acl_world):
    first, second = "(A;OICI;FA;;;BA)", f"(A;OICI;FA;;;{PM_SID})"
    before = f"O:BAG:SYD:PAI{first}{second}"
    found, _, _ = changes(acl_world, before, f"O:BAG:SYD:PAI{second}{first}")
    assert found["changed"] == ["ace order"] and found["saved"] is not None


def test_an_identical_descriptor_is_the_only_clean_result(acl_world):
    found, calls, _ = changes(acl_world, FULL, FULL)
    assert (found["added"], found["removed"], found["changed"], found["saved"]) == (
        [],
        [],
        [],
        None,
    )
    assert all(argv[0] != acl_world[2]["icacls_command"] for argv in calls)


@pytest.mark.parametrize(
    "sddl",
    [
        # F2: a conditional ACE (nested parentheses) must not end the group early and hide the ACE after it.
        'O:BAG:SYD:PAI(A;OICI;FA;;;BA)(XA;;FX;;;S-1-1-0;(@User.Title=="x"))(A;OICI;FA;;;S-1-15-3-1024-1)',
        "O:BAG:SYD:PAI(A;OICI;FA;;;BA) trailing",
        "O:BAG:SYD:PAI(A;OICI;FA;;;BA)(A;OICI",
        "G:SYD:PAI(A;OICI;FA;;;BA)",  # no owner
        "O:BAD:PAI(A;OICI;FA;;;BA)",  # no group
        "O:BAG:SY",  # no DACL section
        "",
        "not an sddl",
    ],
)
def test_an_unparsable_descriptor_is_refused_before_and_after_the_turn(acl_world, sddl):
    root, wt, cfg, _, run = sddl_world(acl_world, [sddl])
    with pytest.raises(ValueError, match="DACL"):
        acl.root_aces(root, wt, cfg, runner=run, platform="win32")
    root, wt, cfg, _, run = sddl_world(acl_world, [FULL, sddl])
    before = acl.root_aces(root, wt, cfg, runner=run, platform="win32")
    with pytest.raises(ValueError, match="DACL"):
        acl.residue(root, wt, cfg, before, ".tmp/agy-acl-saves", runner=run, platform="win32")


def test_a_missing_pre_turn_descriptor_is_refused_not_treated_as_clean(acl_world):
    root, wt, cfg, _, run = sddl_world(acl_world, [FULL])
    for before in (None, (), ("A;;FA;;;BA",)):
        with pytest.raises(ValueError, match="no pre-turn DACL"):
            acl.residue(root, wt, cfg, before, ".tmp/agy-acl-saves", runner=run, platform="win32")


def test_an_empty_dacl_section_is_still_parsed_and_compared(acl_world):
    found, _, _ = changes(acl_world, FULL, "O:BAG:SYD:PAI")
    assert len(found["removed"]) == 3 and found["saved"] is not None


# --- the launcher: any residue keeps the lease ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "found",
    [
        {"added": [], "removed": ["A;;FA;;;BA"], "changed": []},
        {"added": [], "removed": [], "changed": ["flags: 'PAI' -> 'P'"]},
        {"added": [CAP_ACE], "removed": [], "changed": []},
    ],
)
def test_added_removed_or_changed_security_keeps_the_lease_and_is_reported(launcher, found):
    w = launcher
    value = {**found, "capability": [], "saved": str(w.cwd / ".tmp/x.acl")}
    w.monkeypatch.setattr(agy.module("worktree_acl"), "residue", lambda *a, **k: value)
    assert w.invoke(*w.start) == 1
    text = result_of(w)
    assert text.startswith("INCOMPLETE") and "changed the worktree folder security" in text
    assert lease_files(w) and w.cw.load()["worker"]["status"] == "error incomplete"


def test_a_pre_turn_descriptor_read_failure_keeps_the_lease_with_a_named_problem(launcher):
    w = launcher

    def unreadable(*a, **k):
        raise ValueError("cannot read the worktree DACL entries: unparsable security descriptor")

    w.monkeypatch.setattr(agy.module("worktree_acl"), "root_aces", unreadable)
    assert w.invoke(*w.start) == 1
    text = result_of(w)
    assert text.startswith("INCOMPLETE") and "unparsable security descriptor" in text
    assert lease_files(w) and w.cw.load()["worker"]["status"] == "error incomplete"


# --- F3: every guard of the save path -------------------------------------------------------------------------------------


def added_ace_run(world, **kw):
    return residue_of(world, BASE, BASE[:-1] + f")({CAP_ACE})", **kw)


def test_a_junction_at_the_save_directory_is_refused_before_any_tool_call(acl_world, tmp_path):
    _, wt, cfg, calls, _ = acl_world
    target = tmp_path / "elsewhere"
    target.mkdir()
    (wt / ".tmp").mkdir(exist_ok=True)
    make_dir_link(target, wt / ".tmp/agy-acl-saves")
    with pytest.raises(ValueError, match="linked ACL target refused"):
        added_ace_run(acl_world)
    assert not any(argv[0] == cfg["icacls_command"] for argv in calls)
    assert list(target.iterdir()) == []


def test_a_linked_parent_of_the_save_directory_is_refused(acl_world, tmp_path):
    _, wt, cfg, calls, _ = acl_world
    target = tmp_path / "elsewhere"
    target.mkdir()
    make_dir_link(target, wt / "linked")
    with pytest.raises(ValueError, match="linked ACL target refused"):
        added_ace_run(acl_world, save_dir="linked/saves")
    assert (
        not any(argv[0] == cfg["icacls_command"] for argv in calls) and list(target.iterdir()) == []
    )


def test_the_containment_check_stands_alone_when_the_link_check_is_blind(
    acl_world, tmp_path, monkeypatch
):
    # With the link guard disabled the containment check is the only thing keeping the save inside the worktree.
    _, wt, cfg, calls, _ = acl_world
    target = tmp_path / "elsewhere"
    target.mkdir()
    (wt / ".tmp").mkdir(exist_ok=True)
    make_dir_link(target, wt / ".tmp/agy-acl-saves")
    monkeypatch.setattr(acl, "no_links", lambda path: None)
    with pytest.raises(ValueError, match="stay inside the worktree"):
        added_ace_run(acl_world)
    assert (
        not any(argv[0] == cfg["icacls_command"] for argv in calls) and list(target.iterdir()) == []
    )


# --- F4: the hard-link refusal and its cost -----------------------------------------------------------------------------------


def test_a_hard_linked_file_is_refused_for_every_recursive_writer(acl_world):
    root, wt, cfg, calls, run = acl_world
    (wt / "a.txt").write_text("x", encoding="utf8")
    os.link(wt / "a.txt", wt / "b.txt")  # a hard link inside the tree is the pnpm layout
    for fn in (
        lambda: acl.check(root, wt, cfg, runner=run, platform="win32"),
        lambda: acl.check(root, wt, cfg, after=True, runner=run, platform="win32"),
    ):
        with pytest.raises(ValueError, match="hard-linked descendant"):
            fn()
    assert not any(Path(argv[0]).name == "icacls.exe" for argv in calls)


def test_the_registered_walk_is_linear_in_the_tree_size_and_cheap(acl_world):
    root, wt, cfg, _, run = acl_world
    for i in range(30):
        folder = wt / f"d{i}"
        folder.mkdir()
        for j in range(30):
            (folder / f"f{j}.txt").write_text("x", encoding="utf8")
    started = time.perf_counter()
    acl.registered(root, wt, cfg, run)
    assert (
        time.perf_counter() - started < 30
    )  # 930 entries; a gross bound, the measured time is in the task file
