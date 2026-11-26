"""Deduplicated review regressions, with labelled filesystem/kernel doubles."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import agy_guard as guard
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_agy_hook_probe import cells
from test_cli_worker_agy import TOOLS, agy
from test_cli_worker_agy import agy_world as agy_world
from test_owned_process_tree import owned_world as owned_world
from test_owned_process_tree import start, tree
from test_worktree_acl import acl_world as acl_world


@pytest.mark.parametrize(
    "component", ["\uff0egit", "\uff0esecrets", ".\uff47\uff49\uff54", ".\u017fecrets", ".GIT"]
)
def test_nfkc_protected_components_refuse_before_metadata(agy_world, monkeypatch, component):
    monkeypatch.setattr(
        agy.module("worktree_acl"),
        "no_links",
        lambda *a: pytest.fail("protected spelling reached metadata"),
    )
    with pytest.raises(ValueError, match="protected"):
        guard.path_target(str(agy_world.cwd / component / "owned-canary"), agy_world.ax, True)


@pytest.mark.parametrize("parent", ["caf\u00e9", "cafe\u0301"])
def test_decomposed_parent_does_not_hide_protected_component(agy_world, parent):
    with pytest.raises(ValueError, match="protected"):
        guard.path_target(str(agy_world.cwd / parent / "\uff0egit/data"), agy_world.ax, True)


@pytest.mark.parametrize(
    "prefix",
    [
        "//server/share/",
        "\\\\server\\share\\",
        "\uff0f\uff0fserver/share/",
        "/\\server/share/",
        "\\/server/share/",
        "\uff0f\uff3cserver/share/",
        "\uff3c\uff0fserver/share/",
    ],
)
def test_both_unc_prefixes_refuse_before_resolve_or_no_links(agy_world, monkeypatch, prefix):
    acl = agy.module("worktree_acl")
    monkeypatch.setattr(Path, "resolve", lambda *a, **k: pytest.fail("UNC resolution attempted"))
    monkeypatch.setattr(acl, "no_links", lambda *a: pytest.fail("UNC metadata attempted"))
    with pytest.raises(ValueError, match="UNC"):
        guard.path_target(prefix + "owned-canary", agy_world.ax, False)


def test_resolved_protected_target_is_rechecked_even_if_link_layer_misses_it(
    agy_world, monkeypatch
):
    w = agy_world
    alias = w.cwd / "owned-alias/canary"
    protected = w.cwd / ".git/canary"
    original = Path.resolve
    monkeypatch.setattr(agy.module("worktree_acl"), "no_links", lambda *a: None)
    monkeypatch.setattr(
        Path,
        "resolve",
        lambda path, *a, **k: protected if path == alias else original(path, *a, **k),
    )
    with pytest.raises(ValueError, match="resolved protected"):
        guard.path_target(str(alias), w.ax, False)


@given(st.sampled_from(sorted(agy.PROTECTED)), st.booleans())
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_property_protected_nfkc_spellings_never_admit(agy_world, name, uppercase):
    text = name.upper() if uppercase else name
    widened = "".join(chr(ord(c) + 0xFEE0) if 0x21 <= ord(c) <= 0x7E else c for c in text)
    assert unicodedata.normalize("NFKC", widened).casefold() == name
    with pytest.raises(ValueError):
        guard.path_target(str(agy_world.cwd / widened / "owned-canary"), agy_world.ax, True)


def test_linux_production_and_shell_admission_are_explicitly_unsupported(agy_world, monkeypatch):
    w = agy_world
    monkeypatch.setattr(agy, "RUNTIME_PLATFORM", "linux")
    with pytest.raises(ValueError, match="unsupported"):
        agy.resolve_worker(w.cfg, "agy-dev", w.root, w.cwd, "worker", w.config, {})
    with pytest.raises(ValueError, match="unsupported"):
        guard.decide({"toolCall": {"name": "run_command", "args": {"CommandLine": "x"}}}, w.ax)
    with pytest.raises(ValueError, match="unsupported"):
        agy.preflight(w.worker, runner=lambda *a, **k: pytest.fail("unsupported platform spawned"))


def test_linux_escaped_descendant_prevents_complete_exit_claim(owned_world, acl_world):
    """Original group gone, escaped child alive: retain proof/lease, never reset."""
    w = owned_world
    root, wt, cfg, _calls, _run = acl_world
    import worktree_acl as acl

    start(w)  # trusted Windows-boundary double creates the initial owned record
    w.proc.wait(2)
    # The recorded legacy owner uses the Linux refusal path after the setup double.
    w.controller.platform = "linux"
    w.controller.native_windows = False
    escaped_alive = True
    group_checks = []
    w.controller.group = SimpleNamespace(
        active=lambda: group_checks.append(0) or 0, close=lambda: None, terminate=lambda: None
    )
    try:
        with pytest.raises(acl.TreeUnverifiedError), acl.lease(root, wt, cfg):
            try:
                w.controller.finish(2, 3, True)
            except tree.TreeError as exc:
                raise acl.TreeUnverifiedError(str(exc)) from exc
        assert escaped_alive and not w.worker["_owned_process_exit"]
        assert w.worker["tree_unverified"] and w.controller.receipt.is_file()
        assert not group_checks  # the empty PGID is never consulted as tree proof
        assert list((root / cfg["lease_dir"]).glob("*.lock"))
    finally:
        tree.PENDING.pop(str(w.controller.receipt), None)


def test_qualification_requires_linux_refusal_and_authority_shadow_cells():
    probe = agy.module("agy_hook_probe")
    assert {"linux_unsupported", "authority_shadow"} <= probe.REQUIRED_CELLS - probe.ALLOWED_CELLS
    for name in ["linux_unsupported", "authority_shadow"]:
        data = cells()
        data[name]["observed"] = 0
        with pytest.raises(ValueError):
            probe.validate_cells(data)


def test_probe_relative_config_loads_and_keeps_root_containment(agy_world, monkeypatch):
    w = agy_world
    # A private copy: the backend loads and checks the registered `agy_hook_probe`, whose `__file__` must stay real.
    spec = importlib.util.spec_from_file_location(
        "agy_hook_probe_main", TOOLS / "agy_hook_probe.py"
    )
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    artifact = w.root / ".tmp/owned-probe-evidence.txt"
    artifact.write_bytes(b"labelled unit evidence, never a live qualification")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    measurements = cells()
    for cell in measurements.values():
        cell["evidence_sha256"] = digest
    evidence = w.root / ".tmp/evidence.json"
    evidence.write_text(
        json.dumps(
            {
                "schema": "agy-probe-evidence/6",
                "platform": agy.host_platform(),
                "build": agy.build_identity(w.cfg["runtime"], {"probed"}),
                "guard_sha256": agy.guard_digest(w.cfg, w.root),
                "profile_sha256": agy.digest(w.cfg),
                "executable": agy.executable_identity(w.ax),
                "cells": measurements,
                "tools": sorted(agy.TOOLS),
                "artifacts": {artifact.relative_to(w.root).as_posix(): digest},
            }
        ),
        encoding="utf8",
    )
    monkeypatch.chdir(w.root)
    monkeypatch.setattr(probe, "__file__", str(w.root / "tools/agent-workflow/agy_hook_probe.py"))
    monkeypatch.setattr(
        probe.importlib.util,
        "spec_from_file_location",
        lambda *a: SimpleNamespace(loader=SimpleNamespace(exec_module=lambda m: None)),
    )
    monkeypatch.setattr(probe.importlib.util, "module_from_spec", lambda spec: agy)
    monkeypatch.setitem(sys.modules, "agy_backend", agy)
    monkeypatch.setattr(
        sys,
        "argv",
        ["probe", "--config", w.config.relative_to(w.root).as_posix(), "--evidence", str(evidence)],
    )
    assert probe.main() == 0
    output = json.loads((w.root / w.cfg["runtime"]["qualification_file"]).read_text("utf8"))
    assert output["schema"] == "agy-qualification/6" and output["residuals"] == []
    monkeypatch.setattr(
        sys, "argv", ["probe", "--config", "../outside.json", "--evidence", str(evidence)]
    )
    with pytest.raises(ValueError, match="project-local"):
        probe.main()
