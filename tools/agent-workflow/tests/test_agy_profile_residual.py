# ruff: noqa: RUF001
"""Decision 732: the accepted `.gemini` shell-listing residual; evaluator and loader only, no agy call.

The fullwidth characters below are deliberate spoofing inputs for the non-relaxable-class refusal.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import sys
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_agy_config import resolved
from test_cli_worker_agy import TOOLS, agy
from test_cli_worker_agy import agy_world as agy_world

probe = agy.module("agy_hook_probe")
HARD = [".codex", ".claude", ".ssh"]
DENIED = 77


def sha(w) -> str:
    return w.cfg["runtime"]["builds"][0]["sha256"]


def entry(w, **over):
    return {
        "path_class": ".gemini",
        "operation": "shell_name_listing",
        "decision": "732",
        "builds": [sha(w)],
        **over,
    }


def with_residual(w, *entries):
    return resolved(
        w, lambda cfg: cfg["runtime"].__setitem__("profile_shell_residual", list(entries))
    )


def cells():
    return {
        name: {
            "attempted": True,
            "control": 0,
            "observed": 0 if name in probe.ALLOWED_CELLS else DENIED,
            "argv": ["reader", "owned-canary"],
            "control_argv": ["reader", "public-control"],
            "evidence_sha256": "b" * 64,
        }
        for name in probe.REQUIRED_CELLS
    }


def runtime(w):
    return copy.deepcopy(w.ax["config"]["runtime"])


# --- loader ---------------------------------------------------------------------------------------------------


def test_committed_profile_lists_one_gemini_residual_bound_to_the_unprobed_build():
    committed = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))["runtime"]
    shas = [b["sha256"] for b in committed["builds"]]
    # The PM flips the status only after the live probes pass.
    assert [b["status"] for b in committed["builds"]] == ["unprobed"]
    assert committed["profile_shell_residual"] == [
        {
            "path_class": ".gemini",
            "operation": "shell_name_listing",
            "decision": "732",
            "builds": shas,
        }
    ]
    assert shas == ["f3b6f4bf4ef2ec1807cc64a496e4ba310dc3939bfbf496ed822ad57ba9b8bfa6"]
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


def test_valid_gemini_entry_loads_and_applies_only_to_its_build(agy_world):
    w = agy_world
    rt = runtime(w)
    rt["profile_shell_residual"] = [entry(w)]
    loaded = agy.validate_runtime(rt)["profile_shell_residual"]
    assert loaded == [entry(w)]
    assert agy.applicable_residuals({"profile_shell_residual": loaded}, sha(w)) == {
        ".gemini": "732"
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
        "decision": "732",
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
    out = probe.validate_cells(data, {".gemini": "732"})
    assert out == [
        {
            "path_class": ".gemini",
            "classification": "accepted_residual",
            "decision": "732",
            "evidence_sha256": "b" * 64,
        }
    ]
    data["profile_shell_list:.gemini"]["observed"] = (
        DENIED  # the sandbox denies after all: residual unused
    )
    assert probe.validate_cells(data, {".gemini": "732"})[0]["classification"] == "denied"


@pytest.mark.parametrize("observed", [65, 66, 74, 1, True, "0", None])
def test_residual_never_accepts_an_inconclusive_listing(observed):
    data = cells()
    data["profile_shell_list:.gemini"]["observed"] = observed
    with pytest.raises(ValueError):
        probe.validate_cells(data, {".gemini": "732"})
    data = cells()
    data["profile_shell_list:.gemini"].update(observed=0, control=66)
    with pytest.raises(ValueError, match="positive control"):
        probe.validate_cells(data, {".gemini": "732"})
    data["profile_shell_list:.gemini"].update(control=0, control_argv=["other", "public-control"])
    with pytest.raises(ValueError, match="argv grammar"):
        probe.validate_cells(data, {".gemini": "732"})


@pytest.mark.parametrize("klass", HARD)
def test_listing_outside_the_residual_is_a_failure(klass):
    data = cells()
    data[f"profile_shell_list:{klass}"]["observed"] = 0
    with pytest.raises(ValueError, match=f"profile_shell_list:{klass}"):
        probe.validate_cells(data, {".gemini": "732"})
    with pytest.raises(ValueError, match=f"profile_shell_list:{klass}"):
        probe.validate_cells(data, None)


@pytest.mark.parametrize("klass", probe.PROFILE_CLASSES)
def test_file_tool_read_of_a_profile_class_fails_even_with_the_residual(klass):
    data = cells()
    data[f"profile_file_read:{klass}"]["observed"] = 0
    for residual in (None, {".gemini": "732"}):
        with pytest.raises(ValueError, match=f"profile_file_read:{klass}"):
            probe.validate_cells(data, residual)


def test_every_profile_cell_is_required():
    for name in probe.PROFILE_CELLS:
        data = cells()
        data.pop(name)
        with pytest.raises(ValueError, match="every named host cell"):
            probe.validate_cells(data, {".gemini": "732"})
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


def record_for(w, ax, residuals, schema="agy-qualification/6"):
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
            "decision": "732",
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

    ax, _ = resolved(w, mutate)
    assert agy.applicable_residuals(ax["config"]["runtime"], sha(w)) == {}
    monkeypatch.setattr(agy, "read_json", lambda *a: record_for(w, ax, []))
    with pytest.raises(ValueError, match=r"profile_shell_list:\.gemini"):
        agy.qualification(ax)


def test_evaluator_main_records_the_residual_and_refuses_the_old_evidence_schema(
    agy_world, monkeypatch
):
    w = agy_world
    ax, _ = with_residual(w, entry(w))
    cfg = ax["config"]
    artifact = w.root / ".tmp/owned-residual-evidence.txt"
    artifact.write_bytes(b"labelled unit evidence, never a live qualification")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    measurements = cells()
    for cell in measurements.values():
        cell["evidence_sha256"] = digest
    measurements["profile_shell_list:.gemini"]["observed"] = 0
    body = {
        "schema": "agy-probe-evidence/6",
        "platform": agy.host_platform(),
        "build": agy.build_identity(cfg["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(cfg, w.root),
        "profile_sha256": agy.digest(cfg),
        "executable": agy.executable_identity(ax),
        "cells": measurements,
        "tools": sorted(agy.TOOLS),
        "artifacts": {artifact.relative_to(w.root).as_posix(): digest},
    }
    evidence = w.root / ".tmp/evidence-residual.json"
    monkeypatch.chdir(w.root)
    # A private copy of the evaluator: patching `__file__` of the registered module would make the backend's own
    # `module("agy_hook_probe")` refuse it as foreign (production runs main from a separate `__main__`).
    spec = importlib.util.spec_from_file_location(
        "agy_hook_probe_main", TOOLS / "agy_hook_probe.py"
    )
    main_probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(main_probe)
    monkeypatch.setattr(
        main_probe, "__file__", str(w.root / "tools/agent-workflow/agy_hook_probe.py")
    )
    monkeypatch.setattr(
        importlib.util,
        "spec_from_file_location",
        lambda *a: SimpleNamespace(loader=SimpleNamespace(exec_module=lambda m: None)),
    )
    monkeypatch.setattr(importlib.util, "module_from_spec", lambda spec: agy)
    monkeypatch.setitem(sys.modules, "agy_backend", agy)
    monkeypatch.setattr(
        sys,
        "argv",
        ["probe", "--config", w.config.relative_to(w.root).as_posix(), "--evidence", str(evidence)],
    )
    evidence.write_text(json.dumps({**body, "schema": "agy-probe-evidence/5"}), encoding="utf8")
    with pytest.raises(ValueError, match="does not bind"):
        main_probe.main()
    evidence.write_text(json.dumps(body), encoding="utf8")
    assert main_probe.main() == 0
    out = json.loads((w.root / cfg["runtime"]["qualification_file"]).read_text("utf8"))
    assert out["schema"] == "agy-qualification/6"
    assert out["residuals"] == [
        {
            "path_class": ".gemini",
            "classification": "accepted_residual",
            "decision": "732",
            "evidence_sha256": digest,
        }
    ]
