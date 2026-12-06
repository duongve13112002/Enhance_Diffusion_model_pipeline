"""R-261 native recover-tree: phase A releases the row, phase B the worktree.

Labelled doubles: the registry (in memory), the process-state probe, the native backend binding, the
ACL runner and the scratch cleaner. The lease files, receipts and the lease identity are real.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import make_link
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from test_owned_process_tree_host import cw
from test_worktree_acl import acl
from test_worktree_acl import acl_world as acl_world

REAL_BINDING = cw.native_binding
REAL_CHECK, REAL_LEASE = acl.check, acl.lease
LAUNCHER, WORKER = 25656, 13156


def lease_name(wt: Path) -> str:
    """Independent of `lease_target`: the documented identity, normcase of the resolved path."""
    return hashlib.sha256(os.path.normcase(str(wt.resolve())).encode()).hexdigest() + ".lock"


def failing_ai_runner(wt):
    def run(argv, **kwargs):
        if "worktree" in argv:
            return SimpleNamespace(returncode=0, stdout=f"worktree {wt}\0HEAD test\0\0")
        if str(wt) in argv and "/reset" in argv:
            return SimpleNamespace(returncode=0, stdout="")
        return SimpleNamespace(returncode=0, stdout="D:")  # the DACL never regains inheritance

    return run


def native_world(acl_world, tmp_path, monkeypatch, *, backend="codex", states=None, **receipt):
    root, wt, cfg, _calls, run = acl_world
    jobs = tmp_path / "cli-jobs"
    (jobs / "w").mkdir(parents=True, exist_ok=True)
    receipt_file = jobs / "w" / "abc.tree-owner.json"
    body = {
        "schema": "agy-tree-owner/1",
        "host_pid": LAUNCHER,
        "worker": "sess",
        "pid": WORKER,
        "created": 2.0,
        "platform": sys.platform,
        "state": "exit-unverified",
    }
    body.update(receipt)
    receipt_file.write_text(json.dumps(body), encoding="utf8")
    leases = root / cfg["lease_dir"]
    leases.mkdir(parents=True, exist_ok=True)
    lease_file = leases / lease_name(wt)
    lease_file.write_text(f"{LAUNCHER} {uuid.uuid4().hex}", encoding="ascii")
    entry = {
        "backend": backend,
        "session_id": "sess",
        "cwd": str(wt),
        "codex": {},  # opaque here: the binding and the scratch cleaner are doubled
        "status": "error TreeError",
        "launcher_pid": LAUNCHER,
        "launcher_created": 1.0,
        "worker_pid": WORKER,
        "worker_created": 2.0,
        "tree_owner": str(receipt_file),
        "tree_unverified": True,
        "tree_stop_error": "TreeError",
    }
    data: dict[str, dict[str, Any]] = {"w": entry}
    process = {"launcher": "gone", "worker": "gone", **(states or {})}

    class Lock:
        depth = 0

        def __enter__(self):
            Lock.depth += 1

        def __exit__(self, *exc):
            Lock.depth -= 1

    events: list[tuple[Any, ...]] = []
    saved: list[tuple[dict[str, Any], bool]] = []
    real_check = acl.check

    def check(r, c, p, *, after=False, **_kw):
        events.append(("acl", Lock.depth, after))
        return real_check(r, c, p, after=after, runner=run, platform="win32")

    def scratch(cx, cwd, drop_directory=False):
        events.append(("scratch", Lock.depth))
        return []

    monkeypatch.setattr(cw, "ROOT", root)
    monkeypatch.setattr(cw, "JOBS", jobs)
    monkeypatch.setattr(cw, "RegistryLock", Lock)
    monkeypatch.setattr(cw, "load", lambda: data)
    monkeypatch.setattr(
        cw, "save", lambda d: saved.append((copy.deepcopy(d["w"]), lease_file.exists()))
    )
    monkeypatch.setattr(
        cw, "entry_process_state", lambda e, role: (e.get(f"{role}_pid"), process[role])
    )
    monkeypatch.setattr(cw, "native_binding", lambda e: (root, wt, cfg))
    monkeypatch.setattr(cw, "clean_scratch", scratch)
    monkeypatch.setattr(acl, "check", check)

    def no_lease(*a, **k):
        raise AssertionError("recover-tree must never take the worktree lease")

    monkeypatch.setattr(acl, "lease", no_lease)
    return SimpleNamespace(
        root=root,
        wt=wt,
        cfg=cfg,
        run=run,
        entry=entry,
        data=data,
        receipt=receipt_file,
        lease=lease_file,
        saved=saved,
        events=events,
        lock=Lock,
        original=copy.deepcopy(entry),
        token=lease_file.read_bytes(),
    )


def test_native_recovery_releases_row_then_worktree_in_order(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    assert cw.recover_tree("w") == 0
    phase_a, final = w.saved
    # Registry save precedes the lease unlink: the first save still sees the lease.
    assert phase_a[1] is True and phase_a[0]["worktree_quarantined"] is True
    assert "tree_unverified" not in phase_a[0] and "tree_owner" not in phase_a[0]
    assert not any(key in phase_a[0] for key in cw.PROCESS_KEYS)
    recovered = phase_a[0]["tree_recovered"]
    assert recovered["launcher"] == [LAUNCHER, 1.0] and recovered["worker"] == [WORKER, 2.0]
    assert recovered["session"] == "sess" and recovered["platform"] == sys.platform
    assert final[1] is False and "worktree_quarantined" not in final[0]
    assert (
        final[0]["status"] == "error TreeError"
        and "worktree_released_at" in final[0]["tree_recovered"]
    )
    assert not w.lease.exists() and not w.receipt.exists()
    # Long work never runs inside the registry lock; the ACL check is the post-turn reset.
    assert w.events == [("acl", 0, True), ("scratch", 0)]


@pytest.mark.parametrize("worktree_only", [False, True])
@pytest.mark.parametrize("violation", [None, True, False, "marker"])
def test_agy_tree_recovery_requires_bound_clean_integrity(
    acl_world, tmp_path, monkeypatch, worktree_only, violation
):
    w = native_world(acl_world, tmp_path, monkeypatch, backend="agy")
    backend = cw.sibling("agy_backend")
    integrity = cw.sibling("worktree_integrity")
    runtime = {"acl": w.cfg, "worktree_integrity": True}
    identity = {"sha256": backend.RESIDUAL_BUILD_SHA256}
    monkeypatch.setattr(
        backend,
        "require_worker",
        lambda _: {"config": {"runtime": runtime}, "executable": identity},
    )
    monkeypatch.setattr(cw, "native_scratch_leftovers", lambda _: [])
    verified = []

    def check(root, cwd, rt, *, hook_violation):
        assert w.lease.exists() and w.lock.depth == 0
        assert (root, cwd, rt) == (w.root, w.wt, runtime)
        verified.append(hook_violation)
        return "labelled violation" if hook_violation else None

    monkeypatch.setattr(integrity, "check", check)
    if worktree_only:
        # Establish phase A while the flag is unknown, then supply the test's evidence.
        assert cw.recover_tree("w") == 1
    if violation == "marker":
        integrity.refuse(w.root, w.wt, w.cfg, "labelled existing refusal")
        w.entry["agy_hook_violation"] = False
    elif violation is not None:
        w.entry["agy_hook_violation"] = violation
    assert cw.recover_tree("w", worktree_only=worktree_only) == (0 if violation is False else 1)
    assert w.lease.exists() is (violation is not False)
    assert verified == ([violation] if type(violation) is bool else [])


def test_acl_failure_keeps_lease_prints_user_fix_and_never_retries(
    acl_world, tmp_path, monkeypatch, capsys
):
    w = native_world(acl_world, tmp_path, monkeypatch)
    attempts = []

    def deny(*a, **k):
        attempts.append(1)
        raise ValueError("denied")

    monkeypatch.setattr(acl, "check", deny)
    assert cw.recover_tree("w") == 1
    err = capsys.readouterr().err
    assert "User-only fix" in err and str(w.wt) in err and "denied" in err
    assert attempts == [1] and w.lease.read_bytes() == w.token
    row = w.saved[-1][0]
    assert row["worktree_quarantined"] is True and "tree_unverified" not in row
    # The retained lease still blocks every native turn in that worktree.
    with pytest.raises(ValueError, match="held"), REAL_LEASE(w.root, w.wt, w.cfg):
        pass


def test_missing_ai_after_real_reset_keeps_lease(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    runner = failing_ai_runner(w.wt)
    monkeypatch.setattr(
        acl,
        "check",
        lambda r, c, p, *, after=False: REAL_CHECK(
            r, c, p, after=after, runner=runner, platform="win32"
        ),
    )
    assert cw.recover_tree("w") == 1
    assert w.lease.read_bytes() == w.token and w.saved[-1][0]["worktree_quarantined"] is True


@pytest.mark.parametrize("failure", ["leftovers", "crash"])
def test_scratch_failure_keeps_lease(acl_world, tmp_path, monkeypatch, failure):
    w = native_world(acl_world, tmp_path, monkeypatch)

    def scratch(cx, cwd, drop_directory=False):
        if failure == "crash":
            raise OSError("locked")
        return ["scratch/x: locked"]

    monkeypatch.setattr(cw, "clean_scratch", scratch)
    assert cw.recover_tree("w") == 1
    assert w.lease.read_bytes() == w.token and w.saved[-1][0]["worktree_quarantined"] is True
    assert "tree_unverified" not in w.saved[-1][0]


def test_worktree_only_rerun_finishes_after_the_user_fix(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    ok = acl.check
    monkeypatch.setattr(acl, "check", lambda *a, **k: (_ for _ in ()).throw(ValueError("denied")))
    assert cw.recover_tree("w") == 1
    monkeypatch.setattr(acl, "check", ok)
    assert cw.recover_tree("w", worktree_only=True) == 0
    assert not w.lease.exists() and "worktree_quarantined" not in w.saved[-1][0]
    with pytest.raises(SystemExit, match="no quarantined worktree"):
        cw.recover_tree("w", worktree_only=True)


def test_rerun_of_the_row_release_changes_nothing(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    assert cw.recover_tree("w") == 0
    count = len(w.saved)
    with pytest.raises(SystemExit, match="has no unverified owned tree"):
        cw.recover_tree("w")
    assert len(w.saved) == count


@pytest.mark.parametrize(
    "case",
    [
        {"states": {"launcher": "alive"}},
        {"states": {"launcher": "unknown"}},
        {"states": {"worker": "alive"}},
        {"states": {"worker": "unknown"}},
        {"receipt": {"worker": "other"}},
        {"receipt": {"host_pid": 1}},
        {"receipt": {"pid": 1}},
        {"receipt": {"state": "closed"}},
        {"receipt": {"schema": "other/1"}},
        {"receipt": {"platform": "other-os"}},
        {"receipt": {"created": 3.0}},
        {"receipt": {"created": None}},
        {"legacy": True},
        {"no_receipt": True},
        {"foreign_receipt": True},
        {"token": "999 " + "a" * 32},
        {"token": "garbage"},
        {"token": f"0{LAUNCHER} " + "a" * 32},
        {"token": f"{LAUNCHER} " + "A" * 32},
        {"no_lease": True},
        {"lease_is_directory": True},
        {"lease_second_link": True},
        {"shared_cwd": "idle"},
        {"backend": None},
        {"backend": "other"},
    ],
)
def test_phase_a_refuses_without_mechanical_evidence(acl_world, tmp_path, monkeypatch, case):
    backend = case.get("backend", "codex")
    w = native_world(
        acl_world,
        tmp_path,
        monkeypatch,
        backend=backend,
        states=case.get("states"),
        **case.get("receipt", {}),
    )
    if backend is None:
        w.entry.pop("backend")
        w.original.pop("backend")
    if case.get("legacy"):
        w.entry.pop("launcher_created")
        w.original.pop("launcher_created")
    if case.get("no_receipt"):
        w.receipt.unlink()
    if case.get("foreign_receipt"):
        other = w.receipt.parent.parent / "other"
        other.mkdir()
        moved = other / "r.tree-owner.json"
        moved.write_text(w.receipt.read_text(encoding="utf8"), encoding="utf8")
        w.entry["tree_owner"] = w.original["tree_owner"] = str(moved)
        w.receipt = moved
    if "token" in case:
        w.lease.write_text(case["token"], encoding="ascii")
        w.token = w.lease.read_bytes()
    if case.get("no_lease"):
        w.lease.unlink()
    if case.get("lease_is_directory"):
        w.lease.unlink()
        w.lease.mkdir()
    if case.get("lease_second_link"):
        os.link(w.lease, w.lease.with_suffix(".copy"))
    if "shared_cwd" in case:
        w.data["x"] = {"backend": "codex", "status": case["shared_cwd"], "cwd": str(w.wt)}
    with pytest.raises(SystemExit, match=r"^recover-tree refused: ") as caught:
        cw.recover_tree("w")
    assert not w.saved and w.entry == w.original
    assert w.receipt.exists() or case.get("no_receipt")
    assert w.events == []
    if "token" in case or case.get("lease_second_link"):
        assert w.lease.read_bytes() == w.token
    if backend not in {"codex", "agy"}:
        assert "post-turn ACL check and scratch cleanup" in str(caught.value)


def test_a_retired_row_sharing_the_cwd_does_not_block(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    w.data["x"] = {"backend": "codex", "status": "retired", "cwd": str(w.wt)}
    assert cw.recover_tree("w") == 0


def test_cwd_equal_to_the_project_root_is_refused_before_any_change(
    acl_world, tmp_path, monkeypatch
):
    w = native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(cw, "native_binding", lambda e: (w.root, w.root, w.cfg))
    with pytest.raises(SystemExit, match="retained worktree lease unusable"):
        cw.recover_tree("w")
    assert not w.saved and w.lease.read_bytes() == w.token


def test_linked_lease_directory_is_refused(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    directory = w.lease.parent
    shutil.rmtree(directory)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / w.lease.name).write_text(f"{LAUNCHER} {'a' * 32}", encoding="ascii")
    if not make_link(directory, elsewhere, record=True):
        pytest.skip("link creation refused on this host")
    with pytest.raises(SystemExit, match="retained worktree lease unusable"):
        cw.recover_tree("w")
    assert not w.saved and (elsewhere / w.lease.name).exists()


def test_unc_worktree_is_refused_before_metadata(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(cw, "native_binding", REAL_BINDING)
    cb = cw.sibling("codex_backend")
    monkeypatch.setattr(cb, "stored_codex_problem", lambda cx: None)
    w.entry["codex"] = {"project_root": str(w.root), "acl": w.cfg}
    w.entry["cwd"] = r"\\host\share\worktree"
    with pytest.raises(SystemExit, match="UNC path refused"):
        cw.recover_tree("w")
    assert not w.saved


def test_binding_to_another_project_root_is_refused(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(cw, "native_binding", REAL_BINDING)
    monkeypatch.setattr(cw.sibling("codex_backend"), "stored_codex_problem", lambda cx: None)
    w.entry["codex"] = {"project_root": str(tmp_path / "other-root"), "acl": w.cfg}
    with pytest.raises(SystemExit, match="another project root"):
        cw.recover_tree("w")
    assert not w.saved


def test_row_edited_during_phase_b_keeps_the_lease(acl_world, tmp_path, monkeypatch):
    w = native_world(acl_world, tmp_path, monkeypatch)
    real = acl.check

    def edit(*a, **k):
        w.entry["status"] = "idle"
        return real(*a, **k)

    monkeypatch.setattr(acl, "check", edit)
    with pytest.raises(SystemExit, match="changed during recovery"):
        cw.recover_tree("w")
    assert w.lease.read_bytes() == w.token and w.saved[-1][0]["worktree_quarantined"] is True


def test_failed_lease_unlink_keeps_the_quarantine(acl_world, tmp_path, monkeypatch, capsys):
    w = native_world(acl_world, tmp_path, monkeypatch)

    def refuse(target, pid):
        raise PermissionError("held open")

    monkeypatch.setattr(acl, "release_retained_lease", refuse)
    assert cw.recover_tree("w") == 1
    assert len(w.saved) == 1 and w.saved[0][0]["worktree_quarantined"] is True
    assert "lease release" in capsys.readouterr().err


@pytest.mark.parametrize(
    "change",
    [
        {"recovered_platform": "other-os"},
        {"recovered_session": "other"},
        {"token_pid": "999"},
        {"recovered_lease": "elsewhere.lock"},
        {"also_unverified": True},
        {"shared": True},
        {"launcher": "bad"},
    ],
)
def test_worktree_only_refuses_an_unbound_recovery(acl_world, tmp_path, monkeypatch, change):
    w = native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(acl, "check", lambda *a, **k: (_ for _ in ()).throw(ValueError("denied")))
    assert cw.recover_tree("w") == 1
    row = w.entry
    if "recovered_platform" in change:
        row["tree_recovered"]["platform"] = change["recovered_platform"]
    if "recovered_session" in change:
        row["tree_recovered"]["session"] = change["recovered_session"]
    if "token_pid" in change:
        w.lease.write_text(change["token_pid"] + " " + "a" * 32, encoding="ascii")
    if "recovered_lease" in change:
        row["tree_recovered"]["lease"] = str(w.lease.with_name(change["recovered_lease"]))
    if change.get("also_unverified"):
        row["tree_unverified"] = True
    if change.get("shared"):
        w.data["x"] = {"backend": "agy", "status": "idle", "cwd": str(w.wt)}
    if "launcher" in change:
        row["tree_recovered"]["launcher"] = [None, 1.0]
    monkeypatch.setattr(
        acl, "check", lambda *a, **k: pytest.fail("ACL check must not run on an unbound recovery")
    )
    with pytest.raises(SystemExit, match=r"^recover-tree(?: refused)?: "):
        cw.recover_tree("w", worktree_only=True)
    assert w.lease.exists() and row["worktree_quarantined"] is True


def test_worktree_only_refuses_when_the_lease_is_gone_and_changes_nothing(
    acl_world, tmp_path, monkeypatch
):
    # A lease removed by hand after a failed ACL check looks like one unlinked after success.
    w = native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(acl, "check", lambda *a, **k: (_ for _ in ()).throw(ValueError("denied")))
    assert cw.recover_tree("w") == 1
    w.lease.unlink()
    row, saves = copy.deepcopy(w.entry), len(w.saved)
    monkeypatch.setattr(acl, "check", lambda *a, **k: pytest.fail("no ACL work without a lease"))
    monkeypatch.setattr(cw, "clean_scratch", lambda *a, **k: pytest.fail("no scratch work"))
    with pytest.raises(SystemExit, match=r"^recover-tree refused: .*no tool path.*PM inspects"):
        cw.recover_tree("w", worktree_only=True)
    assert w.entry == row and len(w.saved) == saves and not w.lease.exists()
    assert w.entry["worktree_quarantined"] is True
    assert "lease_already_gone_at" not in w.entry["tree_recovered"]


def test_a_gone_lease_clears_nothing_when_the_recovery_does_not_bind(
    acl_world, tmp_path, monkeypatch
):
    w = native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(acl, "check", lambda *a, **k: (_ for _ in ()).throw(ValueError("denied")))
    assert cw.recover_tree("w") == 1
    w.lease.unlink()
    w.entry["tree_recovered"]["session"] = "other"
    with pytest.raises(SystemExit, match="does not bind"):
        cw.recover_tree("w", worktree_only=True)
    assert w.entry["worktree_quarantined"] is True


def test_native_row_still_unverified_with_its_lease_gone_stays_refused(
    acl_world, tmp_path, monkeypatch
):
    w = native_world(acl_world, tmp_path, monkeypatch)
    w.lease.unlink()
    with pytest.raises(SystemExit, match=r"^recover-tree refused: .*no tool path.*PM inspects"):
        cw.recover_tree("w")
    assert not w.saved and w.entry == w.original and w.receipt.exists()


def test_plain_recover_tree_on_a_quarantined_row_names_the_worktree_only_run(
    acl_world, tmp_path, monkeypatch
):
    w = native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(acl, "check", lambda *a, **k: (_ for _ in ()).throw(ValueError("denied")))
    assert cw.recover_tree("w") == 1
    with pytest.raises(SystemExit, match=r"has no unverified owned tree.*--worktree-only"):
        cw.recover_tree("w")
    assert w.lease.exists()


@pytest.mark.parametrize("backend", [None, "claude", "other"])
def test_native_helpers_refuse_a_backend_outside_the_native_set(backend):
    row = {"backend": backend, "cwd": "c", "codex": {}, "agy": {}}
    with pytest.raises(SystemExit, match=r"^recover-tree refused: .*no native binding"):
        REAL_BINDING(row)
    if backend is not None:
        with pytest.raises(ValueError, match="no native scratch cleanup"):
            cw.native_scratch_leftovers(row)


def test_lease_identity_matches_the_lease_context_and_folds_case(acl_world):
    root, wt, cfg, *_ = acl_world
    assert acl.lease_target(root, wt, cfg).name == lease_name(wt)
    with acl.lease(root, wt, cfg) as held:
        assert held == acl.lease_target(root, wt, cfg)
        assert acl.retained_lease_owner(held) == str(os.getpid())
        with pytest.raises(ValueError, match="held"), acl.lease(root, wt, cfg):
            pass
    if os.name == "nt":
        assert acl.lease_target(root, Path(str(wt).upper()), cfg) == acl.lease_target(root, wt, cfg)


def test_release_unlinks_only_the_lease_naming_its_owner(acl_world):
    root, wt, cfg, *_ = acl_world
    target = acl.lease_target(root, wt, cfg, create=True)
    target.write_text(f"{LAUNCHER} {'b' * 32}", encoding="ascii")
    with pytest.raises(ValueError, match="another launcher"):
        acl.release_retained_lease(target, LAUNCHER + 1)
    assert target.exists()
    acl.release_retained_lease(target, LAUNCHER)
    assert not target.exists()


def test_lease_target_creates_nothing_and_unc_is_refused(acl_world):
    root, wt, cfg, *_ = acl_world
    assert not (root / cfg["lease_dir"]).exists()
    acl.lease_target(root, wt, cfg)
    assert not (root / cfg["lease_dir"]).exists()
    with pytest.raises(ValueError, match="UNC"):
        acl.lease_target(root, Path(r"\\host\share\worktree"), cfg)


def test_agy_scratch_must_be_gone_and_codex_leftovers_pass_through(tmp_path, monkeypatch):
    ab = cw.sibling("agy_backend")
    scratch = tmp_path / "agy-scratch"
    scratch.mkdir()
    monkeypatch.setattr(ab, "require_worker", lambda row: {"scratch": str(scratch)})
    monkeypatch.setattr(ab, "clean_scratch", lambda row: None)
    assert cw.native_scratch_leftovers({"backend": "agy"}) == [f"{scratch}: still present"]
    scratch.rmdir()
    assert cw.native_scratch_leftovers({"backend": "agy"}) == []
    monkeypatch.setattr(cw, "clean_scratch", lambda cx, cwd: ["x: left"])
    assert cw.native_scratch_leftovers({"backend": "codex", "codex": {}, "cwd": "c"}) == ["x: left"]


def test_recovered_rows_free_the_slot_and_native_send_is_refused(
    acl_world, tmp_path, monkeypatch, capsys
):
    w = native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(acl, "check", lambda *a, **k: (_ for _ in ()).throw(ValueError("denied")))
    other = {"backend": "claude", "status": "idle"}
    assert cw.recover_tree("w") == 1
    # The quarantined (recovered) row holds no slot; an unverified one did.
    monkeypatch.setattr(cw, "entry_process_state", lambda e, role: (None, cw.NO_PID))
    cw.require_admission({"w": w.entry, "y": other}, 1)
    assert "unverified owned tree" not in capsys.readouterr().err
    with pytest.raises(SystemExit, match="capacity"):
        cw.require_admission({"w": {**w.original}, "y": other}, 1)
    args = SimpleNamespace(cmd="send", name="w")
    monkeypatch.setattr(cw, "load", lambda: {"w": w.entry})
    with pytest.raises(SystemExit, match="recovered, not verified"):
        cw.leased_worker_command(None, args, None, None)


def test_retire_of_a_quarantined_row_names_the_worktree_only_command(
    acl_world, tmp_path, monkeypatch
):
    native_world(acl_world, tmp_path, monkeypatch)
    monkeypatch.setattr(acl, "check", lambda *a, **k: (_ for _ in ()).throw(ValueError("denied")))
    assert cw.recover_tree("w") == 1
    monkeypatch.setattr(cw.sibling("codex_backend"), "stored_codex_problem", lambda cx: None)

    def held(*a, **k):
        raise ValueError("worktree turn lease is held; wait or ask PM to inspect a stale owner")

    monkeypatch.setattr(cw, "execute_leased_command", held)
    args = SimpleNamespace(cmd="retire", name="w")
    with pytest.raises(SystemExit, match=r"--worktree-only"):
        cw.leased_worker_command(None, args, None, None)


RECEIPT_FIELDS = ["schema", "platform", "worker", "host_pid", "pid", "created", "state"]
JSON_VALUES = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(2**40), max_value=2**40),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=12),
)


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    field=st.sampled_from(RECEIPT_FIELDS),
    value=JSON_VALUES,
    token=st.one_of(
        st.text(alphabet="0123456789abcdefABCDEF ", max_size=40),
        st.builds(
            lambda pid, hexed: f"{pid} {hexed}",
            st.integers(min_value=0, max_value=10**6),
            st.text(alphabet="0123456789abcdef", min_size=1, max_size=40),
        ),
    ),
)
def test_property_any_receipt_or_token_mismatch_refuses_with_zero_change(
    acl_world, tmp_path, monkeypatch, field, value, token
):
    w = native_world(acl_world, tmp_path, monkeypatch)
    body = json.loads(w.receipt.read_text(encoding="utf8"))
    # An independent statement of what binds: the exact recorded field, or any recoverable state.
    receipt_binds = value == body[field] or (
        field == "state" and isinstance(value, str) and value in cw.RECOVERABLE_RECEIPT_STATES
    )
    token_binds = re.fullmatch(rf"{LAUNCHER} [0-9a-f]{{32}}", token) is not None
    assume(not (receipt_binds and token_binds))
    body[field] = value
    w.receipt.write_text(json.dumps(body), encoding="utf8")
    w.lease.write_text(token, encoding="ascii")
    snapshot = (w.receipt.read_bytes(), w.lease.read_bytes())
    with pytest.raises(SystemExit, match=r"^recover-tree refused: "):
        cw.recover_tree("w")
    assert snapshot == (w.receipt.read_bytes(), w.lease.read_bytes())
    assert not w.saved and w.entry == w.original and w.events == []
