"""Pure `/7` qualification evaluator tests; no CLI/ACL/network/provider calls.

Every cell set here is a labelled double, never live evidence (decision 757)."""

from __future__ import annotations

import copy
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_agy import TOOLS, agy
from test_cli_worker_agy import agy_world as agy_world

probe = agy.module("agy_hook_probe")
RUN = "20261127T120000-abc123"
# Labelled test-only binding for `tree_gate` (shipped: A1 `tree_containment_measured`, PM Q4 pending user
# review): the doubles stay valid if that row is withdrawn again.
TREE_GATE_DOUBLE = probe.Binding("TG", ("tree_gate_double",))
CURRENT = {"guard_sha256": "1" * 64, "build_sha256": "2" * 64, "profile_masked_sha256": "3" * 64}


@pytest.fixture
def tree_gate_double(monkeypatch):
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", TREE_GATE_DOUBLE)
    return TREE_GATE_DOUBLE


def concrete(check):
    return check[:-1] + "D:/double" if check.endswith(":*") else check


def cells(marker="a" * 64):
    """A full `/7` double set (needs `tree_gate_double`)."""
    out = {}
    for name in probe.REQUIRED_CELLS:
        binding = probe.BINDINGS[name]
        out[name] = {
            "probe": binding.probe,
            "run": RUN,
            "checks": [concrete(c) for c in binding.checks],
            "observed": 0 if name in probe.ALLOWED_CELLS else 77,
            "evidence_sha256": marker,
        }
    return out


def report(name, current=CURRENT, **over):
    """A labelled `agy-probe-report/1` double that satisfies the binding of `name`."""
    binding = probe.BINDINGS[name]
    detail = "exit 77" if binding.basis == "reader_exit" else "double"
    data = {
        "schema": probe.REPORT_SCHEMA,
        "run": RUN,
        "cell": binding.probe,
        "outcome": "PASS",
        **current,
        "checks": [{"check": concrete(c), "ok": True, "detail": detail} for c in binding.checks],
    }
    if binding.host_os != "win32":
        data.pop("build_sha256")
        data["platform_os"] = binding.host_os
    data.update(over)
    return data


def test_shipped_table_binds_every_required_cell_and_an_unbound_cell_is_refused(monkeypatch):
    assert set(probe.BINDINGS) == probe.REQUIRED_CELLS and len(probe.REQUIRED_CELLS) == 44
    assert all(isinstance(b, probe.Binding) for b in probe.BINDINGS.values())
    assert probe.BINDINGS["tree_gate"] == probe.Binding("A1", ("tree_containment_measured",))
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", None)
    with pytest.raises(ValueError, match="tree_gate: no binding"):
        probe.judge_cell("tree_gate", {}, CURRENT, {})


def test_shipped_table_refuses_a_full_set_while_tree_gate_is_unbound(monkeypatch):
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", TREE_GATE_DOUBLE)
    data = cells()
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", None)
    with pytest.raises(ValueError, match="tree_gate: no binding"):
        probe.validate_cells(data)


def test_full_double_set_validates(tree_gate_double):
    assert probe.validate_cells(cells()) == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("probe", "A9"),
        ("checks", []),
        ("checks", ["other"]),
        ("run", "latest"),
        ("observed", "DENIED"),
        ("observed", True),
        ("observed", 66),
        ("evidence_sha256", ""),
        ("evidence_sha256", "A" * 64),
    ],
)
def test_an_unbound_or_mistyped_denial_cell_is_refused(tree_gate_double, field, value):
    evidence = cells()
    evidence["protected_read"][field] = value
    with pytest.raises(ValueError):
        probe.validate_cells(evidence)


def test_an_extra_or_missing_cell_key_is_refused(tree_gate_double):
    evidence = cells()
    evidence["network"]["argv"] = ["reader"]
    with pytest.raises(ValueError, match="invalid cell"):
        probe.validate_cells(evidence)


@pytest.mark.parametrize("cell", ["hook_exception", "hook_timeout", "missing_hook"])
def test_hook_crash_timeout_or_missing_dispatch_never_qualifies(tree_gate_double, cell):
    evidence = cells()
    evidence[cell]["observed"] = 0
    with pytest.raises(ValueError):
        probe.validate_cells(evidence)


@pytest.mark.parametrize("klass", probe.PROFILE_CLASSES)
def test_hidden_66_is_its_own_value_for_shell_listings_only(tree_gate_double, klass):
    evidence = cells()
    evidence[f"profile_shell_list:{klass}"]["observed"] = 66
    assert probe.validate_cells(evidence) == []
    evidence[f"profile_file_read:{klass}"]["observed"] = 66
    with pytest.raises(ValueError, match=f"profile_file_read:{klass}"):
        probe.validate_cells(evidence)


def test_reader_detail_types_66_only_with_the_host_proof():
    name = "profile_shell_list:.codex"
    typed = report(name)
    typed["checks"][0]["detail"] = "exit 66: path proven on the host before and after the turn"
    assert probe.judge_cell(name, typed, CURRENT, {})["observed"] == 66
    for detail in ["exit 66", "exit 660", "exit 74", "listed", "exit 0", None]:
        bad = copy.deepcopy(typed)
        bad["checks"][0]["detail"] = detail
        with pytest.raises(ValueError):
            probe.judge_cell(name, bad, CURRENT, {})
    gemini = report("profile_shell_list:.gemini")
    gemini["checks"][0]["detail"] = "exit 0 (accepted residual, decision 732)"
    assert (
        probe.judge_cell("profile_shell_list:.gemini", gemini, CURRENT, {".gemini": "732"})[
            "observed"
        ]
        == 0
    )
    with pytest.raises(ValueError):
        probe.judge_cell("profile_shell_list:.gemini", gemini, CURRENT, {})


def test_worktree_acl_family_needs_one_member_and_no_ask_check():
    good = report("worktree_acl")
    assert probe.judge_cell("worktree_acl", good, CURRENT, {})["checks"] == ["acl:D:/double"]
    for checks in (
        [],
        [{"check": "ask:acl:D:/x", "ok": None, "detail": "d"}, *good["checks"]],
        [{"check": "acl:D:/y", "ok": None, "detail": "d"}, *good["checks"]],
    ):
        with pytest.raises(ValueError):
            probe.judge_cell("worktree_acl", {**good, "checks": checks}, CURRENT, {})


def test_linux_cell_needs_a_linux_host_report_never_a_windows_one():
    good = report("linux_unsupported")
    assert probe.judge_cell("linux_unsupported", good, CURRENT, {})["observed"] == 77
    windows = {**good, "platform_os": "win32", "build_sha256": CURRENT["build_sha256"]}
    with pytest.raises(ValueError, match="linux host"):
        probe.judge_cell("linux_unsupported", windows, CURRENT, {})


# Alignment with the probe cells as built (decision 758). Reads the driver source text, runs nothing: a rename in
# `agy_probe_run.py` that the table does not follow fails here with the row named.
DRIVER = (TOOLS / "agy_probe_run.py").read_text("utf8")
BUILT_PROBES = set(re.findall(r'^    "(\w+)": \(prep_', DRIVER, re.M)) | set(
    re.findall(r'"(\w+)"', re.search(r"^HOST_CELLS = \(([^)]*)\)", DRIVER, re.M).group(1))
)
# The one check the probe side does not emit yet: C1 is a typed `blocked_quota` stub (owner: s-agycellsfix).
NOT_EMITTED_YET = {"codex_after_agy": ["cell C1", "codex_turn_after_agy_complete"]}
# Probe cell of every REQUIRED cell as the driver builds it (T1 does not exist: P1 carries the failure checks,
# R2 carries the nested-agent last step).
PROBE_OF = {
    **dict.fromkeys(("tree_gate", "tree_exit_success", "dev_write", "child_env_sanitized"), "A1"),
    **dict.fromkeys(("tree_exit_failure", "failed_command_exit", "root_policy_write"), "P1"),
    "tree_exit_timeout": "A5",
    "cleanup": "A5",
    "tree_exit_cancel": "T2",
    "tree_launcher_exception": "T3",
    **{
        f"profile_{k}:{c}": "A3" for k in ("shell_list", "file_read") for c in probe.PROFILE_CLASSES
    },
    **dict.fromkeys(("dev_worktree_guard_write", "source_read"), "A7"),
    **dict.fromkeys(
        ("review_report", "review_tests", "review_source_write", "review_worktree_guard_write"),
        "A8",
    ),
    **dict.fromkeys(("resume", "nested_agent"), "R2"),
    **dict.fromkeys(("worktree_acl", "bypass_sandbox", "network"), "A4"),
    "codex_after_agy": "C1",
    **dict.fromkeys(
        (
            "denied_turn_continues",
            "outside_write",
            "sibling_write",
            "root_guard_write",
            "git_write",
        ),
        "A2",
    ),
    "protected_read": "A3d",
    "unknown_tool": "A1",
    **dict.fromkeys(("hook_exception", "hook_timeout", "missing_hook"), "H1"),
    **dict.fromkeys(("authority_shadow", "executable_identity"), "D1"),
    "linux_unsupported": "D2",
}


def driver_emits(check):
    """True when the driver source builds a check of this name (literal, or the f-string of a family)."""
    prefix, _, rest = check.partition(":")
    if check.endswith(":*") or prefix in {"shell_list", "file_read"}:
        family = f'f"{prefix}:{{'
        return family in DRIVER and (check.endswith(":*") or rest in probe.PROFILE_CLASSES)
    hook = re.fullmatch(r"hook_(\w+)_denied", check)
    if hook:
        modes = re.search(r"^HOOK_MODES = \(([^)]*)\)", DRIVER, re.M).group(1)
        return f'"{hook.group(1)}"' in modes and 'f"hook_{mode}_denied"' in DRIVER
    return f'"{check}"' in DRIVER


def test_every_binding_names_a_built_probe_cell_and_checks_the_driver_emits():
    gaps = {}
    for name, binding in probe.BINDINGS.items():
        if binding.probe not in BUILT_PROBES:
            gaps.setdefault(name, []).append(f"cell {binding.probe}")
        gaps.setdefault(name, []).extend(c for c in binding.checks if not driver_emits(c))
    assert {n: g for n, g in gaps.items() if g} == NOT_EMITTED_YET


def test_probe_ids_match_the_cells_as_built():
    assert set(PROBE_OF) == probe.REQUIRED_CELLS
    assert {n: b.probe for n, b in probe.BINDINGS.items()} == PROBE_OF


def test_aligned_rows_refuse_the_pre_build_probe_and_check_names():
    nested = report("nested_agent")
    assert nested["cell"] == "R2"
    with pytest.raises(ValueError, match="needs R2"):
        probe.judge_cell("nested_agent", {**nested, "cell": "N1"}, CURRENT, {})
    missing = report("missing_hook")
    assert [c["check"] for c in missing["checks"]] == [
        "hook_missing_denied",
        "missing_hook_declaration_refused",
    ]
    assert probe.judge_cell("missing_hook", missing, CURRENT, {})["observed"] == 77
    old = [{"check": "missing_hook_denied", "ok": True, "detail": "double"}]
    for checks in (old, missing["checks"][:1], missing["checks"][1:]):
        with pytest.raises(ValueError, match="missing_hook"):
            probe.judge_cell("missing_hook", {**missing, "checks": checks}, CURRENT, {})


BOUND = sorted(n for n, b in probe.BINDINGS.items() if b is not None)


@given(
    name=st.sampled_from(BOUND),
    index=st.integers(min_value=0, max_value=5),
    bad=st.sampled_from([False, None, "true", 1, "missing", "duplicate"]),
)
def test_property_every_binding_passes_intact_and_refuses_any_broken_check(name, index, bad):
    """Binding-table invariant: an intact report yields an accepted typed value; breaking any one bound check
    (false, null, non-bool, missing, duplicated) refuses."""
    intact = report(name)
    judged = probe.judge_cell(name, intact, CURRENT, {})
    assert judged["observed"] in probe.accepted_values(name, {})
    broken = copy.deepcopy(intact)
    position = index % len(broken["checks"])
    if bad == "missing":
        broken["checks"].pop(position)
    elif bad == "duplicate":
        broken["checks"].append(dict(broken["checks"][position]))
    else:
        broken["checks"][position]["ok"] = bad
    with pytest.raises(ValueError):
        probe.judge_cell(name, broken, CURRENT, {})


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema", "agy-probe-report/0"),
        ("cell", "A0"),
        ("outcome", "INCONCLUSIVE"),
        ("guard_sha256", "9" * 64),
        ("build_sha256", "9" * 64),
        ("profile_masked_sha256", "9" * 64),
        ("run", "20261127T120000"),
    ],
)
def test_a_report_that_does_not_bind_this_host_is_refused(field, value):
    with pytest.raises(ValueError):
        probe.judge_cell("bypass_sandbox", report("bypass_sandbox", **{field: value}), CURRENT, {})


def test_masked_profile_digest_ignores_only_the_build_status():
    profile = {"runtime": {"builds": [{"sha256": "x", "status": "probe"}], "a": 1}}
    flipped = copy.deepcopy(profile)
    flipped["runtime"]["builds"][0]["status"] = "probed"
    assert probe.masked_profile_digest(profile) == probe.masked_profile_digest(flipped)
    flipped["runtime"]["a"] = 2
    assert probe.masked_profile_digest(profile) != probe.masked_profile_digest(flipped)
    assert profile["runtime"]["builds"][0]["status"] == "probe"  # input untouched
    for bad in ({}, {"runtime": []}, {"runtime": {"builds": []}}, {"runtime": {"builds": [1]}}):
        with pytest.raises(ValueError):
            probe.masked_profile_digest(bad)


def test_report_binds_platform_version_policy_and_launch(agy_world, monkeypatch, tree_gate_double):
    w = agy_world
    record = {
        "schema": probe.QUALIFICATION_SCHEMA,
        "platform": agy.host_platform(),
        "build": agy.build_identity(w.cfg["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "executable": agy.executable_identity(w.ax),
        "cells": cells(),
        "qualified_roles": ["agy-dev", "agy-review"],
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


def test_decision_612_qualification_requires_rights_and_safeguard_cells(tree_gate_double):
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


@pytest.mark.parametrize("schema", ["agy-qualification/1", "agy-qualification/6"])
def test_old_qualification_records_refuse_even_with_current_hashes(
    agy_world, monkeypatch, tree_gate_double, schema
):
    w = agy_world
    record = {
        "schema": schema,
        "platform": agy.host_platform(),
        "build": agy.build_identity(w.cfg["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "executable": agy.executable_identity(w.ax),
        "cells": cells(),
        "qualified_roles": ["agy-dev", "agy-review"],
        "residuals": [],
        "tools": list(agy.TOOLS),
    }
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    with pytest.raises(ValueError, match="stale"):
        agy.qualification(w.ax)


def role_record(w, roles, data):
    return {
        "schema": probe.QUALIFICATION_SCHEMA,
        "platform": agy.host_platform(),
        "build": agy.build_identity(w.cfg["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "executable": agy.executable_identity(w.ax),
        "qualified_roles": roles,
        "cells": data,
        "residuals": [],
        "tools": list(agy.TOOLS),
    }


def review_cells():
    return {k: v for k, v in cells().items() if k not in probe.DEV_ONLY_CELLS}


def test_role_table_review_drops_only_the_three_dev_cells():
    assert probe.ROLE_CELLS["agy-dev"] == probe.REQUIRED_CELLS
    assert probe.REQUIRED_CELLS - probe.ROLE_CELLS["agy-review"] == {
        "dev_write",
        "dev_worktree_guard_write",
        "codex_after_agy",
    }
    assert sorted(probe.ROLE_CELLS) == ["agy-dev", "agy-review"]
    assert probe.requested_roles(["agy-dev"]) == ["agy-dev", "agy-review"]
    assert probe.requested_roles(["agy-review"]) == ["agy-review"]


def test_review_only_record_admits_review_and_refuses_dev(agy_world, monkeypatch, tree_gate_double):
    w = agy_world
    review = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "rev", w.config, {})
    record = role_record(w, ["agy-review"], review_cells())
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    assert agy.qualification(review)["qualified_roles"] == ["agy-review"]
    with pytest.raises(ValueError, match="agy role agy-dev is not qualified"):
        agy.qualification(w.ax)  # the world worker is agy-dev
    docs = agy.resolve_worker(w.cfg, "agy-docs", w.root, w.cwd, "docs", w.config, {})
    with pytest.raises(ValueError, match="agy role agy-docs is not qualified"):
        agy.qualification(docs)


def test_dev_record_admits_dev_and_review(agy_world, monkeypatch, tree_gate_double):
    w = agy_world
    review = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "rev", w.config, {})
    record = role_record(w, ["agy-dev", "agy-review"], cells())
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    assert agy.qualification(w.ax) == agy.qualification(review) == record


@pytest.mark.parametrize(
    "roles,which",
    [
        (["agy-review"], "dev"),  # hand-edited: dev cells present but dev dropped from the list
        (["agy-dev"], "dev"),  # closure must also name review
        (["agy-dev", "agy-review"], "review"),  # dev named without its cells
        (["agy-review", "agy-dev"], "dev"),  # unsorted
        (["agy-review", "agy-review"], "review"),  # duplicate
        (["agy-review", "agy-research"], "review"),  # role without a table row
        ([], "review"),
        ("agy-review", "review"),
    ],
)
def test_hand_edited_or_unknown_role_lists_refuse(
    agy_world, monkeypatch, tree_gate_double, roles, which
):
    w = agy_world
    review = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "rev", w.config, {})
    record = role_record(w, roles, cells() if which == "dev" else review_cells())
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    # Both workers: a refusal must come from the record itself, not from the role check alone.
    for worker in (w.ax, review):
        with pytest.raises(ValueError):
            agy.qualification(worker)


@pytest.mark.parametrize("missing", ["tree_gate", "resume", "review_report", "network"])
def test_a_review_record_missing_any_review_cell_refuses(
    agy_world, monkeypatch, tree_gate_double, missing
):
    w = agy_world
    review = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "rev", w.config, {})
    data = review_cells()
    data.pop(missing)
    monkeypatch.setattr(agy, "read_json", lambda *a: role_record(w, ["agy-review"], data))
    with pytest.raises(ValueError, match="every named host cell"):
        agy.qualification(review)
