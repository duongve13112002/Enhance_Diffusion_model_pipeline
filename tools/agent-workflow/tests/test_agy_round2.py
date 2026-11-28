"""Final class regressions. Installation/kernel trust is explicitly doubled."""

from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import agy_guard as guard
import guard_config as gc
import pytest
import shell_targets as shell
import tool_guard as tg
from hypothesis import given
from hypothesis import strategies as st
from test_agy_hook_probe import cells, probe
from test_agy_hook_probe import tree_gate_double as tree_gate_double
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_codex import world as world

# Labelled `tree_gate` binding double (see `test_agy_hook_probe.TREE_GATE_DOUBLE`).
pytestmark = pytest.mark.usefixtures("tree_gate_double")


def record(w, schema=probe.QUALIFICATION_SCHEMA):
    current = schema == probe.QUALIFICATION_SCHEMA
    data = {
        "schema": schema,
        "platform": agy.host_platform(),
        # A legacy record carries a forged build; only the current schema binds the real build.
        "build": agy.build_identity(w.cfg["runtime"], {"probed"})
        if current
        else {"sha256": "0" * 64, "os_version": "legacy"},
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "cells": cells(),
        "tools": sorted(agy.TOOLS),
    }
    if current:
        data["executable"] = agy.executable_identity(w.ax)
        data["residuals"] = []
        data["qualified_roles"] = ["agy-dev", "agy-review"]
    else:
        data["cells"].pop("executable_identity")
    target = w.root / w.cfg["runtime"]["qualification_file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data), encoding="utf8")
    return data


def test_sibling_worktree_cli_cannot_run_as_host_preflight(agy_world):
    """Real v3 record and inert replaced sibling bytes; no qualification double."""
    w = agy_world
    sibling = w.cwd.parent / "other-worker/agy.exe"
    sibling.parent.mkdir()
    sibling.write_bytes(b"owned inert sibling fixture")
    cfg = copy.deepcopy(w.cfg)
    cfg["runtime"]["agy_command"] = str(sibling)
    with pytest.raises(ValueError):
        agy.resolve_worker(cfg, "agy-dev", w.root, w.cwd, "worker", w.config, {})
    worker = copy.deepcopy(w.worker)
    worker["agy"]["config"] = cfg
    # Match the forged legacy row's actual profile/guard digests, not the old fixture profile.
    record(SimpleNamespace(root=w.root, cfg=cfg), "agy-qualification/3")
    sibling.write_bytes(b"owned replaced sibling fixture")
    with pytest.raises(ValueError):
        agy.preflight(worker, runner=lambda *a, **k: pytest.fail("sibling CLI executed"))


def test_real_qualification_binds_full_cli_bytes_and_refuses_equal_metadata_replacement(agy_world):
    w = agy_world
    expected = record(w)
    assert agy.qualification(w.ax) == expected
    cli = Path(w.cfg["runtime"]["agy_command"])
    before = cli.stat()
    cli.write_bytes(b"x" * before.st_size)
    os.utime(cli, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(ValueError, match="identity changed"):
        agy.preflight(w.worker, runner=lambda *a, **k: pytest.fail("replaced CLI executed"))


def test_installation_write_proof_is_rechecked_before_host_version(agy_world, monkeypatch):
    w = agy_world
    record(w)
    native = agy.module("native_authority")

    def writable(path, **kw):
        raise ValueError("worker-writable installation double")

    monkeypatch.setattr(native, "protected_file", writable)
    with pytest.raises(ValueError):
        agy.preflight(w.worker, runner=lambda *a, **k: pytest.fail("untrusted CLI executed"))


def test_cached_pin_rechecks_installation_parent_before_host_launch(agy_world, monkeypatch):
    w = agy_world
    record(w)
    native = agy.module("native_authority")
    parent = Path(w.cfg["runtime"]["agy_command"]).parent

    def parent_writable(path, **kw):
        if path == parent:
            raise ValueError("worker-writable parent installation double")

    monkeypatch.setattr(native, "protected_file", parent_writable)
    with pytest.raises(ValueError, match="worker-writable parent"):
        agy.preflight(w.worker, runner=lambda *a, **k: pytest.fail("untrusted parent CLI ran"))


def test_cli_replaced_after_preflight_refuses_before_wrapper_launch(agy_world, monkeypatch):
    w = agy_world
    record(w)
    agy.preflight(w.worker)
    cli = Path(w.cfg["runtime"]["agy_command"])
    before = cli.stat()
    cli.write_bytes(b"z" * before.st_size)
    os.utime(cli, ns=(before.st_atime_ns, before.st_mtime_ns))
    cw = agy.module("cli_worker")
    monkeypatch.setattr(cw, "update_entry", lambda *a, **k: True)
    controller = SimpleNamespace(
        start=lambda *a, **k: pytest.fail("replaced CLI reached wrapper spawn"),
        finish=lambda *a: False,
    )
    monkeypatch.setattr(agy.module("owned_process_tree"), "factory", lambda *a: controller)
    with pytest.raises(ValueError, match="identity changed"):
        cw.launch_agy_process(
            "unit",
            w.worker,
            agy.build_command(w.worker, w.root / "brief.md", False),
            {},
            w.root / ".tmp/unit.log",
            1,
            w.root / ".tmp/unit.err",
        )


def test_v3_or_missing_identity_record_never_authorizes_host_execution(agy_world):
    w = agy_world
    record(w, "agy-qualification/3")
    with pytest.raises(ValueError):
        agy.preflight(w.worker, runner=lambda *a, **k: pytest.fail("v3 launched"))


def test_cli_in_shared_write_namespace_refuses(agy_world):
    w = agy_world
    cfg = copy.deepcopy(w.cfg)
    path = w.root / cfg["runtime"]["shared_write_paths"][0] / "agy.exe"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"owned inert shared writer fixture")
    cfg["runtime"]["agy_command"] = str(path)
    with pytest.raises(ValueError):
        agy.resolve_worker(cfg, "agy-dev", w.root, w.cwd, "worker", w.config, {})


def context(w, change=True):
    cfg = gc.load(w.root / "tools/agent-workflow/guard_config.json")
    marker = w.root / cfg["push_guard"]["marker_dir"] / ("a" * 40)
    marker.parent.mkdir(parents=True)
    marker.write_text("owned marker", encoding="utf8")
    other = w.root / ".tmp/another-repository"
    other.mkdir()
    command = f'Set-Location "{other}"; git push' if change else "git push"
    ctx = tg.Context(
        {"tool_name": "PowerShell", "tool_input": {"command": command}, "cwd": str(w.root)},
        cfg,
        argparse.Namespace(git_mode="pm", worktree=None),
        w.root,
    )
    return ctx, other


def test_partial_unknown_head_cannot_authorize_push(agy_world, monkeypatch):
    w = agy_world
    ctx, other = context(w)
    assert set(ctx.bases()) == {w.root, other}
    monkeypatch.setattr(
        tg,
        "_head_sha",
        lambda repo, *a, **k: (
            tg.HeadLookup("known", "a" * 40) if repo == w.root else tg.HeadLookup("unverified", "")
        ),
    )
    assert tg.check_push(ctx)


def test_redirected_repository_cannot_borrow_the_marked_root(agy_world):
    w = agy_world
    ctx, _ = context(w, False)
    redirected = tg.Context(
        {
            "tool_name": "PowerShell",
            "tool_input": {"command": "git --git-dir=unverified push"},
            "cwd": str(w.root),
        },
        ctx.cfg,
        argparse.Namespace(git_mode="pm", worktree=None),
        w.root,
    )
    assert tg.check_push(redirected)


@pytest.mark.parametrize("known", [True, False])
def test_push_known_marker_and_all_unknown_controls(agy_world, monkeypatch, known):
    ctx, _ = context(agy_world, False)
    monkeypatch.setattr(
        tg,
        "_head_sha",
        lambda *a, **k: (
            tg.HeadLookup("known", "a" * 40) if known else tg.HeadLookup("unverified", "")
        ),
    )
    assert bool(tg.check_push(ctx)) is not known


def test_alias_candidate_unknown_is_not_dropped_and_successful_absence_is_typed(
    agy_world, monkeypatch
):
    w = agy_world
    ctx, _other = context(w)
    monkeypatch.setattr(
        tg,
        "_alias_at",
        lambda ctx, directory, name: (
            ("status", None) if directory == w.root else (None, "unavailable")
        ),
    )
    assert tg._git_alias(ctx, "unit")[1] == "unavailable"
    monkeypatch.setattr(tg, "_alias_at", lambda *a: (None, None))
    assert tg._git_alias(ctx, "unit") == (None, None)
    monkeypatch.setattr(
        tg,
        "_alias_at",
        lambda ctx, directory, name: (
            ("status", None) if directory == w.root else ("!owned-inert-alias", None)
        ),
    )
    assert tg._git_alias(ctx, "unit")[0].startswith("!")


@given(
    st.sampled_from(["/", "\\", "\uff0f", "\uff3c"]),
    st.sampled_from(["/", "\\", "\uff0f", "\uff3c"]),
)
def test_property_every_leading_separator_pair_is_unc(first, second):
    assert gc.is_unc(first + second + "server/share")
    assert not gc.is_unc("x" + first + second + "server/share")


@pytest.mark.parametrize("prefix", ["/\\", "\\/", "\uff0f\uff3c", "\uff3c\uff0f"])
def test_mixed_unc_all_entrypoints_refuse_before_any_filesystem_call(
    agy_world, monkeypatch, prefix
):
    w = agy_world
    native = agy.module("native_authority")
    acl = agy.module("worktree_acl")
    text = prefix + "server/share/canary"
    monkeypatch.setattr(Path, "resolve", lambda *a, **k: pytest.fail("UNC resolve reached"))
    monkeypatch.setattr(Path, "lstat", lambda *a, **k: pytest.fail("UNC metadata reached"))
    for call in [
        lambda: guard.path_target(text, w.ax, False),
        lambda: native.absolute(text),
        lambda: gc._native_path(text, "native"),
        lambda: gc.resolve_path(text),
        lambda: acl.no_links(Path(text)),
    ]:
        with pytest.raises(ValueError):
            call()


@pytest.mark.parametrize("prefix", ["/\\", "\\/", "\uff0f\uff3c", "\uff3c\uff0f"])
def test_mixed_unc_shell_and_candidate_paths_never_touch_filesystem(agy_world, monkeypatch, prefix):
    w = agy_world
    policy = shell.PathPolicy(w.root, [".tmp"], 5)
    text = prefix + "server/share/canary"
    monkeypatch.setattr(os.path, "realpath", lambda *a, **k: pytest.fail("UNC realpath reached"))
    monkeypatch.setattr(Path, "lstat", lambda *a, **k: pytest.fail("UNC lstat reached"))
    assert isinstance(policy._candidates(text, "ps", [w.root]), str)
    assert shell.cwd_candidates(w.root, [text], "ps") is None
    assert tg._resolve_all(text, [w.root]) is None
    assert not tg._inside(Path(text), w.root)


def test_codex_identity_is_required_before_version_and_turn(world, monkeypatch):
    from test_cli_worker_codex import cb, cw, identified_dict

    w = world
    worker = identified_dict(w)
    cx = worker["codex"]
    cx["executable"]["sha256"] = "0" * 64
    # Merge 647: check_version became binary_gate -> identify_installed; the stale identity still refuses
    # before the version runner launches anything (4f1e4c32).
    with pytest.raises(ValueError, match="executable identity changed"):
        cb.identify_installed(
            cx, {}, w.cwd, None, runner=lambda *a, **k: pytest.fail("stale Codex version launched")
        )
    with pytest.raises(ValueError):
        cw.launch_turn("unit", worker, cx["command"], {}, w.tmp / "unit.log", 1)


def test_arbitrary_project_python_is_not_the_trusted_host_bootstrap(tmp_path):
    native = agy.module("native_authority")
    impostor = tmp_path / ".venv/Scripts/owned.exe"
    impostor.parent.mkdir(parents=True)
    impostor.write_bytes(b"inert executable, never executed")
    with pytest.raises(ValueError):
        native.bootstrap_identity(tmp_path, impostor)
