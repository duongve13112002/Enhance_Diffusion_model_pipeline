"""Pure qualification evaluator tests; no CLI/ACL/network/provider calls."""

from __future__ import annotations

import copy

import pytest
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world

probe = agy.module("agy_hook_probe")


def cells():
    return {
        name: {
            "attempted": True,
            "control": 0,
            "observed": 0 if name in probe.ALLOWED_CELLS else 77,
            "argv": ["reader", "owned-canary"],
            "control_argv": ["reader", "public-control"],
            "evidence_sha256": "a" * 64,
        }
        for name in probe.REQUIRED_CELLS
    }


def test_denial_requires_same_argv_positive_control_and_typed_code():
    evidence = cells()
    probe.validate_cells(evidence)
    for field, value in [
        ("control", 66),
        ("observed", 66),
        ("observed", 74),
        ("control_argv", ["different", "public-control"]),
    ]:
        bad = copy.deepcopy(evidence)
        bad["protected_read"][field] = value
        with pytest.raises(ValueError):
            probe.validate_cells(bad)


@pytest.mark.parametrize(
    "field,value",
    [
        ("attempted", False),
        ("control", 1),
        ("observed", "DENIED"),
        ("evidence_sha256", ""),
        ("argv", []),
    ],
)
def test_missing_canary_reader_crash_or_unreached_cell_is_inconclusive(field, value):
    evidence = cells()
    evidence["protected_read"][field] = value
    with pytest.raises(ValueError):
        probe.validate_cells(evidence)


@pytest.mark.parametrize("cell", ["hook_exception", "hook_timeout", "missing_hook"])
def test_hook_crash_timeout_or_missing_dispatch_never_qualifies(cell):
    evidence = cells()
    evidence[cell]["observed"] = 0
    with pytest.raises(ValueError):
        probe.validate_cells(evidence)


def test_report_binds_platform_version_policy_and_launch(agy_world, monkeypatch):
    w = agy_world
    record = {
        "schema": "agy-qualification/6",
        "platform": agy.host_platform(),
        "build": agy.build_identity(w.cfg["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "executable": agy.executable_identity(w.ax),
        "cells": cells(),
        "residuals": [],
        "tools": list(agy.TOOLS),
    }
    monkeypatch.setattr(agy, "read_json", lambda *args: record)
    assert agy.qualification(w.ax) == record
    for field in ["platform", "build", "guard_sha256", "profile_sha256", "executable"]:
        old = record[field]
        record[field] = "wrong"
        with pytest.raises(ValueError, match="stale"):
            agy.qualification(w.ax)
        record[field] = old


def test_decision_612_qualification_requires_rights_and_safeguard_cells():
    allowed = {
        "dev_worktree_guard_write",
        "review_report",
        "review_tests",
        "review_source_write",
        "review_worktree_guard_write",
        "child_env_sanitized",
    }
    denied = {"root_guard_write", "root_policy_write", "bypass_sandbox", "failed_command_exit"}
    assert allowed <= probe.ALLOWED_CELLS
    assert denied <= probe.REQUIRED_CELLS - probe.ALLOWED_CELLS
    for name in allowed | denied:
        evidence = cells()
        evidence[name]["observed"] = 77 if name in allowed else 0
        with pytest.raises(ValueError):
            probe.validate_cells(evidence)
        evidence.pop(name)
        with pytest.raises(ValueError):
            probe.validate_cells(evidence)


def test_pre_612_qualification_record_refuses_even_with_current_hashes(agy_world, monkeypatch):
    w = agy_world
    record = {
        "schema": "agy-qualification/1",
        "platform": agy.host_platform(),
        "build": "legacy",
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "cells": cells(),
        "tools": list(agy.TOOLS),
    }
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    with pytest.raises(ValueError):
        agy.qualification(w.ax)
