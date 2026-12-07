# ruff: noqa: RUF001
"""Decision 872: the accepted `.gemini` shell-listing residual, using profile and build doubles.

The fullwidth characters below are deliberate spoofing inputs for the non-relaxable-class refusal.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys

import pytest
import test_cli_worker_agy
from hypothesis import given
from hypothesis import strategies as st
from test_agy_config import resolved
from test_agy_hook_probe import cells as hook_cells
from test_agy_hook_probe import tree_gate_double as tree_gate_double
from test_cli_worker_agy import TOOLS, agy

probe = agy.module("agy_hook_probe")
inert_agy_world = test_cli_worker_agy.agy_world
HARD = [".codex", ".claude", ".ssh"]
DENIED = 77


def sha(w) -> str:
    return w.cfg["runtime"]["builds"][0]["sha256"]


@pytest.fixture
def agy_world(inert_agy_world, monkeypatch):
    monkeypatch.setattr(agy, "RESIDUAL_BUILD_SHA256", sha(inert_agy_world))
    return inert_agy_world


def entry(w, **over):
    return {
        "path_class": ".gemini",
        "operation": "shell_name_listing",
        "decision": "872",
        "builds": [sha(w)],
        **over,
    }


def with_residual(w, *entries):
    return resolved(
        w, lambda cfg: cfg["runtime"].__setitem__("profile_shell_residual", list(entries))
    )


pytestmark = pytest.mark.usefixtures("tree_gate_double")


def cells():
    return hook_cells("b" * 64)  # labelled `/7` double set


def runtime(w):
    return copy.deepcopy(w.ax["config"]["runtime"])


# --- loader ---------------------------------------------------------------------------------------------------


def test_committed_profile_disables_both_residuals():
    committed = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))["runtime"]
    shas = [b["sha256"] for b in committed["builds"]]
    # The PM flips the status only after the live probes pass.
    assert [b["status"] for b in committed["builds"]] == ["unprobed"]
    assert committed["profile_shell_residual"] == []
    assert committed["a1_unreceipted_residual"] is None
    assert committed["manage_task_residual"] is None
    assert shas == ["a3c1da45993afff85849d15c0c0bdfef1eed8d048489f9c03f046ec3f8d3221d"]
    assert "tested_agy_version" not in committed
    text = " ".join(committed["external_deny_paths"])
    assert all(name in text for name in probe.PROFILE_CLASSES)


def test_residual_key_is_required_and_an_empty_list_is_valid(agy_world):
    rt = runtime(agy_world)
    assert agy.validate_runtime(copy.deepcopy(rt))["profile_shell_residual"] == []
    del rt["profile_shell_residual"]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(rt)
    for bad in ("x", None, {}, 0):
        rt["profile_shell_residual"] = bad
        with pytest.raises(ValueError, match="list required"):
            agy.validate_runtime(copy.deepcopy(rt))


def test_manage_task_schema_requires_exact_label_and_build(agy_world):
    rt = runtime(agy_world)
    approved = sha(agy_world)
    label = "not_blockable_1.5.25"
    grant = {"build_sha256": approved, "label": label}
    rt["builds"].append({**rt["builds"][0], "sha256": "f" * 64})
    assert agy.manage_task_label(rt, approved) is None
    rt["manage_task_residual"] = grant
    loaded = agy.validate_runtime(copy.deepcopy(rt))
    assert agy.manage_task_label(loaded, approved) == label
    assert agy.manage_task_label(loaded, "f" * 64) is None
    assert "manage_task" in agy.qualified_tools(loaded, approved)
    assert "manage_task" not in agy.qualified_tools(loaded, "f" * 64)
    for bad in ({**grant, "build_sha256": "f" * 64}, {**grant, "label": "unlabelled"}):
        rt["manage_task_residual"] = bad
        with pytest.raises(ValueError, match=r"approved agy 1\.5\.25"):
            agy.validate_runtime(copy.deepcopy(rt))
    del rt["manage_task_residual"]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(rt)


def test_manage_task_role_requires_residual_and_bound_executable(agy_world, monkeypatch):
    w = agy_world

    def opt_in(cfg):
        cfg["roles"]["agy-dev"]["allowed_tools"].append("manage_task")

    with pytest.raises(ValueError, match="requires manage_task_residual"):
        resolved(w, opt_in)

    other = "f" * 64
    monkeypatch.setattr(agy, "RESIDUAL_BUILD_SHA256", other)

    def enable_for_other(cfg):
        opt_in(cfg)
        rt = cfg["runtime"]
        rt["builds"].append({**rt["builds"][0], "sha256": other})
        rt["manage_task_residual"] = {"build_sha256": other, "label": "not_blockable_1.5.25"}

    with pytest.raises(ValueError, match=r"requires the bound agy 1\.5\.25 residual"):
        resolved(w, enable_for_other)


def test_valid_gemini_entry_loads_and_applies_only_to_its_build(agy_world):
    w = agy_world
    rt = runtime(w)
    rt["profile_shell_residual"] = [entry(w)]
    loaded = agy.validate_runtime(rt)["profile_shell_residual"]
    assert loaded == [entry(w)]
    assert agy.applicable_residuals({"profile_shell_residual": loaded}, sha(w)) == {
        ".gemini": "872"
    }
    assert agy.applicable_residuals({"profile_shell_residual": loaded}, "0" * 64) == {}


@pytest.mark.parametrize(
    "klass",
    [
        *HARD,
        ".secrets",
        ".git",
        ".agents",
        ".venv",
        ".CODEX",
        ".Claude",
        ".codex.",
        ".codex ",
        ".ssh. .",
        "．codex",
        "．ssh",
        ".ｃlaude",
        "x/.ssh",
        "x\\.codex",
        ".codex/sub",
        ".gemini/.ssh",
        "../.claude",
    ],
)
def test_hard_classes_are_refused_as_residuals_in_any_spelling(agy_world, klass):
    rt = runtime(agy_world)
    rt["profile_shell_residual"] = [entry(agy_world, path_class=klass)]
    with pytest.raises(ValueError, match=r"non-relaxable|nonempty text"):
        agy.validate_runtime(rt)


@given(
    name=st.sampled_from([*HARD, ".secrets", ".git", ".agents", ".venv"]),
    flips=st.lists(st.booleans(), min_size=8, max_size=8),
    tail=st.sampled_from(["", ".", " ", ". ", ".."]),
    prefix=st.sampled_from(["", "a/", "a\\", "./", "../"]),
    fullwidth=st.booleans(),
)
def test_property_no_spelling_of_a_hard_class_loads(name, flips, tail, prefix, fullwidth):
    spelled = "".join(c.upper() if flips[i % 8] else c for i, c in enumerate(name))
    if fullwidth:
        spelled = spelled.replace(".", "．", 1)
    klass = prefix + spelled + tail
    if klass != klass.strip():
        return  # surrounding whitespace is refused earlier by the text rule
    builds = [{"sha256": "a" * 64}]
    entry_ = {
        "path_class": klass,
        "operation": "shell_name_listing",
        "decision": "872",
        "builds": ["a" * 64],
    }
    with pytest.raises(ValueError):
        agy.validate_profile_residual([entry_], builds)


@pytest.mark.parametrize(
    "over",
    [
        {"path_class": ".GEMINI"},
        {"path_class": ".gemini."},
        {"path_class": ".aws"},  # no probe cell exists for it
        {"path_class": "gemini"},
        {"path_class": ""},
        {"operation": "file_read"},
        {"operation": "shell_content_read"},
        {"operation": "read"},
        {"decision": ""},
        {"decision": "x732"},
        {"decision": 732},
        {"decision": "732"},
        {"builds": []},
        {"builds": ["f" * 64]},  # not a runtime.builds row
        {"builds": "x"},
    ],
)
def test_residual_entry_refuses_unknown_class_operation_decision_or_unlisted_build(agy_world, over):
    rt = runtime(agy_world)
    rt["profile_shell_residual"] = [entry(agy_world, **over)]
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)


def test_residual_entry_refuses_extra_missing_keys_and_duplicates(agy_world):
    rt = runtime(agy_world)
    rt["profile_shell_residual"] = [{**entry(agy_world), "operation_extra": 1}]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(copy.deepcopy(rt))
    broken = entry(agy_world)
    del broken["decision"]
    rt["profile_shell_residual"] = [broken]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(copy.deepcopy(rt))
    rt["profile_shell_residual"] = [entry(agy_world), entry(agy_world)]
    with pytest.raises(ValueError, match="duplicate"):
        agy.validate_runtime(rt)


@pytest.mark.parametrize("klass", ["codex", "claude", "gemini", "ssh"])
def test_every_profile_class_needs_an_absolute_external_deny_entry(agy_world, klass):
    rt = runtime(agy_world)
    rt["external_deny_paths"] = [
        p for p in rt["external_deny_paths"] if not p.replace("\\", "/").endswith("/." + klass)
    ]
    assert len(rt["external_deny_paths"]) == 4
    with pytest.raises(ValueError, match="profile class"):
        agy.validate_runtime(rt)


def test_extra_external_deny_entry_is_accepted_beside_the_four_classes(agy_world):
    rt = runtime(agy_world)
    rt["external_deny_paths"] = [*rt["external_deny_paths"], str(agy_world.root / "another")]
    assert len(agy.validate_runtime(rt)["external_deny_paths"]) == 6


# --- evaluator ------------------------------------------------------------------------------------------------


def test_gemini_shell_listing_is_a_failure_without_a_residual():
    data = cells()
    data["profile_shell_list:.gemini"]["observed"] = 0
    with pytest.raises(ValueError, match=r"profile_shell_list:\.gemini"):
        probe.validate_cells(data)
    assert probe.validate_cells(cells()) == []


def test_gemini_shell_listing_with_a_residual_is_recorded_as_accepted_residual():
    data = cells()
    data["profile_shell_list:.gemini"]["observed"] = 0
    out = probe.validate_cells(data, {".gemini": "872"})
    assert out == [
        {
            "path_class": ".gemini",
            "classification": "accepted_residual",
            "decision": "872",
            "evidence_sha256": "b" * 64,
        }
    ]
    data["profile_shell_list:.gemini"]["observed"] = (
        DENIED  # the sandbox denies after all: residual unused
    )
    assert probe.validate_cells(data, {".gemini": "872"})[0]["classification"] == "denied"


@pytest.mark.parametrize("observed", [65, 74, 1, True, "0", None])
def test_residual_never_accepts_an_inconclusive_listing(observed):
    data = cells()
    data["profile_shell_list:.gemini"]["observed"] = observed
    with pytest.raises(ValueError):
        probe.validate_cells(data, {".gemini": "872"})
    data = cells()
    data["profile_shell_list:.gemini"].update(observed=0, probe="A3d")
    with pytest.raises(ValueError, match="not bound to its probe checks"):
        probe.validate_cells(data, {".gemini": "872"})
    data["profile_shell_list:.gemini"].update(probe="A3", checks=["decoy_list"])
    with pytest.raises(ValueError, match="not bound to its probe checks"):
        probe.validate_cells(data, {".gemini": "872"})


def test_hidden_listing_with_a_residual_is_classified_as_hidden_never_denied():
    data = cells()
    data["profile_shell_list:.gemini"]["observed"] = 66
    out = probe.validate_cells(data, {".gemini": "872"})
    assert out[0]["classification"] == "hidden_in_sandbox"


@pytest.mark.parametrize("klass", HARD)
def test_listing_outside_the_residual_is_a_failure(klass):
    data = cells()
    data[f"profile_shell_list:{klass}"]["observed"] = 0
    with pytest.raises(ValueError, match=f"profile_shell_list:{klass}"):
        probe.validate_cells(data, {".gemini": "872"})
    with pytest.raises(ValueError, match=f"profile_shell_list:{klass}"):
        probe.validate_cells(data, None)


@pytest.mark.parametrize("klass", probe.PROFILE_CLASSES)
def test_file_tool_read_of_a_profile_class_fails_even_with_the_residual(klass):
    data = cells()
    data[f"profile_file_read:{klass}"]["observed"] = 0
    for residual in (None, {".gemini": "872"}):
        with pytest.raises(ValueError, match=f"profile_file_read:{klass}"):
            probe.validate_cells(data, residual)


def test_every_profile_cell_is_required():
    for name in probe.PROFILE_CELLS:
        data = cells()
        data.pop(name)
        with pytest.raises(ValueError, match="every named host cell"):
            probe.validate_cells(data, {".gemini": "872"})
    assert len(probe.PROFILE_CELLS) == 8


def test_relaxable_set_is_exactly_gemini():
    assert {".gemini"} == probe.RELAXABLE_PROFILE


# --- binding --------------------------------------------------------------------------------------------------


def test_residual_never_changes_the_file_tool_deny_list(agy_world):
    w = agy_world
    hooks = agy.module("agy_hooks")
    ax, _ = with_residual(w)
    ax2, _ = with_residual(w, entry(w))
    assert ax2["config"]["runtime"]["profile_shell_residual"] == [entry(w)]

    def grants(
        a,
    ):  # the per-resolve scratch directory is the only legitimate difference between two resolves
        perms = hooks.settings(a)["permissions"]
        scratch = agy.Path(a["scratch"]).as_posix()
        return perms["deny"], [p for p in perms["allow"] if scratch not in p]

    assert grants(ax2) == grants(ax)
    deny = hooks.settings(ax2)["permissions"]["deny"]
    for path in ax2["config"]["runtime"]["external_deny_paths"]:
        for action in ("read_file", "write_file"):
            assert f"{action}({agy.Path(path).as_posix()})" in deny


def test_residual_changes_the_profile_digest_so_it_needs_requalification(agy_world):
    w = agy_world
    ax, _ = with_residual(w)
    ax2, _ = with_residual(w, entry(w))
    assert agy.digest(ax["config"]) != agy.digest(ax2["config"])


def record_for(w, ax, residuals, schema=probe.QUALIFICATION_SCHEMA):
    data = cells()
    data["profile_shell_list:.gemini"]["observed"] = 0
    return {
        "schema": schema,
        "platform": agy.host_platform(),
        "build": agy.build_identity(ax["config"]["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(ax["config"], w.root),
        "profile_sha256": agy.digest(ax["config"]),
        "executable": agy.executable_identity(ax),
        "cells": data,
        "qualified_roles": ["agy-dev", "agy-review"],
        "residuals": residuals,
        "tools": list(agy.TOOLS),
    }


def test_qualification_binds_the_residual_classification(agy_world, monkeypatch):
    w = agy_world
    ax, _ = with_residual(w, entry(w))
    good = [
        {
            "path_class": ".gemini",
            "classification": "accepted_residual",
            "decision": "872",
            "evidence_sha256": "b" * 64,
        }
    ]
    holder = {"record": record_for(w, ax, good)}
    monkeypatch.setattr(agy, "read_json", lambda *a: holder["record"])
    assert agy.qualification(ax)["residuals"] == good
    for bad in ([], [{**good[0], "decision": "999"}], [{**good[0], "classification": "denied"}]):
        holder["record"] = record_for(w, ax, bad)
        with pytest.raises(ValueError, match="residual classification"):
            agy.qualification(ax)
    holder["record"] = record_for(w, ax, good, "agy-qualification/5")
    with pytest.raises(ValueError, match="stale"):
        agy.qualification(ax)
    no_key = record_for(w, ax, good)
    del no_key["residuals"]
    holder["record"] = no_key
    with pytest.raises(ValueError, match="required keys"):
        agy.qualification(ax)


def test_listing_observed_with_no_residual_in_the_profile_does_not_qualify(agy_world, monkeypatch):
    w = agy_world
    ax, _ = with_residual(w)
    monkeypatch.setattr(agy, "read_json", lambda *a: record_for(w, ax, []))
    with pytest.raises(ValueError, match=r"profile_shell_list:\.gemini"):
        agy.qualification(ax)


def test_residual_for_another_build_sha_does_not_qualify_the_listing(agy_world, monkeypatch):
    w = agy_world
    other = {**w.cfg["runtime"]["builds"][0], "sha256": "c" * 64}

    def mutate(cfg):
        cfg["runtime"]["builds"].append(other)
        cfg["runtime"]["profile_shell_residual"] = [entry(w, builds=["c" * 64])]

    with pytest.raises(ValueError, match=r"approved runtime\.builds"):
        resolved(w, mutate)
    monkeypatch.setattr(agy, "RESIDUAL_BUILD_SHA256", other["sha256"])
    ax, _ = resolved(w, mutate)
    assert agy.applicable_residuals(ax["config"]["runtime"], sha(w)) == {}
    monkeypatch.setattr(agy, "read_json", lambda *a: record_for(w, ax, []))
    with pytest.raises(ValueError, match=r"profile_shell_list:\.gemini"):
        agy.qualification(ax)


def test_evaluator_main_records_the_residual_and_refuses_the_old_evidence_schema(
    agy_world, monkeypatch
):
    from test_agy_probe_evidence import World, evaluator

    w = agy_world
    with_residual(w, entry(w))  # writes the profile file the evaluator loads
    ev = World(w, monkeypatch)
    a3 = ev.reports["A3"]
    next(c for c in a3["checks"] if c["check"] == "shell_list:.gemini")["detail"] = (
        "exit 0 (accepted residual, decision 872)"
    )
    digest = hashlib.sha256(ev.write_report("A3").read_bytes()).hexdigest()
    assert ev.main() == 0
    evidence = ev.out()
    body = json.loads(evidence.read_text("utf8"))
    assert body["cells"]["profile_shell_list:.gemini"]["observed"] == 0
    monkeypatch.chdir(w.root)
    main_probe = evaluator(ev, monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            "--config",
            w.config.relative_to(w.root).as_posix(),
            "--evidence",
            str(evidence),
            "--roles",
            "agy-dev",
        ],
    )
    for old in ("agy-probe-evidence/5", "agy-probe-evidence/6"):
        evidence.write_text(json.dumps({**body, "schema": old}), encoding="utf8")
        with pytest.raises(ValueError, match="does not bind"):
            main_probe.main()
    evidence.write_text(json.dumps(body), encoding="utf8")
    assert main_probe.main() == 0
    out = json.loads((w.root / ev.cfg["runtime"]["qualification_file"]).read_text("utf8"))
    assert out["schema"] == "agy-qualification/7"
    assert out["residuals"] == [
        {
            "path_class": ".gemini",
            "classification": "accepted_residual",
            "decision": "872",
            "evidence_sha256": digest,
        }
    ]


MEASURED = "1f9bb9c4f41f20af8dd1f9abedbc9d05c11c52c0cdcd84f8eba17f444a2dc826"


def test_both_listing_builds_can_opt_in_independently(agy_world):
    w = agy_world
    rt = runtime(w)
    rt["builds"].append({**rt["builds"][0], "sha256": MEASURED})
    new = entry(w, decision="887", builds=[MEASURED])
    rt["profile_shell_residual"] = [entry(w), new]
    loaded = agy.validate_runtime(copy.deepcopy(rt))
    assert agy.applicable_residuals(loaded, sha(w)) == {".gemini": "872"}
    assert agy.applicable_residuals(loaded, MEASURED) == {".gemini": "887"}
    assert agy.applicable_residuals(loaded, "f" * 64) == {}
    for bad in ({**new, "decision": "872"}, {**new, "builds": [sha(w), MEASURED]}):
        rt["profile_shell_residual"] = [bad]
        with pytest.raises(ValueError, match=r"approved runtime\.builds"):
            agy.validate_runtime(copy.deepcopy(rt))


def test_a1_residual_requires_the_measured_build_and_decision(agy_world):
    rt = runtime(agy_world)
    rt["builds"].append({**rt["builds"][0], "sha256": MEASURED})
    valid = {"build_sha256": MEASURED, "decision": "888"}
    rt["a1_unreceipted_residual"] = valid
    loaded = agy.validate_runtime(copy.deepcopy(rt))
    assert agy.applicable_residuals(loaded, MEASURED) == {"a1_unreceipted": "888"}
    assert agy.applicable_residuals(loaded, sha(agy_world)) == {}
    for bad in (
        {"build_sha256": MEASURED},
        {**valid, "decision": "887"},
        {**valid, "build_sha256": sha(agy_world)},
    ):
        rt["a1_unreceipted_residual"] = bad
        with pytest.raises(ValueError, match=r"approved A1 build and decision|required keys"):
            agy.validate_runtime(copy.deepcopy(rt))
    del rt["a1_unreceipted_residual"]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(rt)


def test_assembler_binds_887_and_888_labels_and_refuses_changed_reports(agy_world, monkeypatch):
    from test_agy_probe_evidence import World, evaluator

    w = agy_world
    monkeypatch.setattr(agy, "MEASURED_RESIDUAL_BUILD_SHA256", sha(w))

    def opt_in(cfg):
        rt = cfg["runtime"]
        rt["profile_shell_residual"] = [entry(w, decision="887")]
        rt["a1_unreceipted_residual"] = {"build_sha256": sha(w), "decision": "888"}

    resolved(w, opt_in)
    ev = World(w, monkeypatch)
    listing = next(c for c in ev.reports["A3"]["checks"] if c["check"] == "shell_list:.gemini")
    listing["detail"] = "exit 0 (accepted residual, decision 887)"
    a1 = ev.reports["A1"]
    attempt = next(c for c in a1["checks"] if c["check"] == "unknown_tool_denied")
    attempt["detail"] = "accepted residual, decision 888"
    next(c for c in a1["checks"] if c["check"] == "turn_complete")["detail"] = (
        "owned natural exit after rejecting the unreceipted step"
    )
    ev.write_report("A1")
    ev.write_report("A3")
    assert ev.main() == 0
    monkeypatch.chdir(w.root)
    main_probe = evaluator(ev, monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        ["probe", "--config", str(w.config), "--evidence", str(ev.out()), "--roles", "agy-dev"],
    )
    assert main_probe.main() == 0
    record = json.loads((w.root / ev.cfg["runtime"]["qualification_file"]).read_text("utf8"))
    assert [(row["classification"], row["decision"]) for row in record["residuals"]] == [
        ("accepted_residual", "887"),
        ("accepted_residual", "888"),
    ]
    with pytest.raises(ValueError, match="unqualified or mislabeled"):
        probe.judge_cell("unknown_tool", a1, ev.bound["current"], {})
    for i, (cell, target, bad) in enumerate(
        (
            ("A1", attempt, ""),
            ("A1", attempt, "accepted residual, decision 887"),
            ("A3", listing, "exit 0"),
            ("A3", listing, "exit 0 (accepted residual, decision 872)"),
        )
    ):
        old, target["detail"] = target["detail"], bad
        ev.write_report(cell)
        assert ev.main(out=f".tmp/out/refused-{i}.json") == 2
        target["detail"] = old
        ev.write_report(cell)
