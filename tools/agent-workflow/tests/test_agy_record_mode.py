"""A1 readiness: the file-tool argument names are measured by the probe record run, so the committed `<measured ...>`
placeholders load only there (as a deny-and-record marker) and are refused for every other use. Labelled fake agy
doubles only; no real agy, provider or network call."""

from __future__ import annotations

import copy
import json
import os
import types

import agy_guard as guard
import pytest
from test_agy_probe_run import (
    COMMITTED,
    REAL_EXIT3_OUTPUT,
    a1,
    check,
    deny,
    ok,
    slot_forms,
    slot_step,
)
from test_agy_probe_run import pw as pw
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher

import agy_probe_run as pr
import agy_turn_check as tc

FILE_TOOLS = ("read_file", "write_file", "edit_file")
SCHEMAS = {**COMMITTED["runtime"]["tool_schemas"], "edit_file": agy.placeholder_schema("edit_file")}


def with_placeholders(world, tools=FILE_TOOLS):
    """Rewrite the world's profile file so the given file tools hold the committed placeholders."""
    cfg = json.loads(world.config.read_text("utf8"))
    for tool in tools:
        cfg["runtime"]["tool_schemas"][tool] = copy.deepcopy(SCHEMAS[tool])
    world.config.write_text(json.dumps(cfg), encoding="utf8")
    return cfg


def load(world, **kw):
    return agy.load_config(world.config, root=world.root, **kw)


@pytest.fixture(autouse=True)
def no_probe_run_left_active():
    yield
    agy.leave_probe_run()


def test_the_template_in_source_equals_the_committed_placeholders():
    for tool in FILE_TOOLS:
        assert agy.placeholder_schema(tool) == SCHEMAS[tool]
    assert tc.RECORD_ONLY == agy.RECORD_ONLY and {"A1"} == agy.RECORD_CELLS
    assert {"A1"} == pr.RECORD_MODE


def test_a_record_run_loads_the_placeholders_as_the_record_only_marker(agy_world):
    with_placeholders(agy_world)
    schemas = load(agy_world, record_cell="A1")["runtime"]["tool_schemas"]
    assert all(schemas[t] == agy.RECORD_ONLY for t in FILE_TOOLS)
    assert (
        schemas["run_command"]["command_key"] == "CommandLine"
    )  # the measured command key stays enforced
    agy.enter_probe_run("A1")  # the launcher's own load inside the run window
    assert load(agy_world)["runtime"]["tool_schemas"]["read_file"] == agy.RECORD_ONLY


def test_each_file_tool_is_independent_so_a_measured_key_stays_enforced(agy_world):
    cfg = with_placeholders(agy_world, ("write_file",))
    schemas = load(agy_world, record_cell="A1")["runtime"]["tool_schemas"]
    assert schemas["write_file"] == agy.RECORD_ONLY
    assert schemas["read_file"] == cfg["runtime"]["tool_schemas"]["read_file"]


@pytest.mark.parametrize("cell", [None, "A2", "A3", "A3d", "A4", "A5", "a1", ""])
def test_every_other_load_still_refuses_the_placeholders(agy_world, cell):
    with_placeholders(agy_world)
    with pytest.raises(ValueError, match="placeholders"):
        load(agy_world, record_cell=cell)
    agy.enter_probe_run(cell or "A2")  # an active non-record probe run does not admit them either
    with pytest.raises(ValueError, match="placeholders"):
        load(agy_world)


@pytest.mark.parametrize("cell", [None, "A1"])
def test_a_profile_file_may_never_carry_the_marker(agy_world, cell):
    cfg = with_placeholders(agy_world)
    cfg["runtime"]["tool_schemas"]["read_file"] = {"record_only": True}
    agy_world.config.write_text(json.dumps(cfg), encoding="utf8")
    with pytest.raises(ValueError, match="not a profile value"):
        load(agy_world, record_cell=cell)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.update(optional=["Extra"], types={**s["types"], "Extra": "text"}),
        lambda s: s["types"].update({s["path_key"]: "text"}),
        lambda s: s.update(path_key="<measured write path key>"),
        lambda s: s.update(required=["<guess>"], path_key="<guess>", types={"<guess>": "path"}),
    ],
)
def test_only_the_exact_committed_placeholder_is_admitted(agy_world, mutate):
    cfg = with_placeholders(agy_world)
    mutate(cfg["runtime"]["tool_schemas"]["read_file"])
    agy_world.config.write_text(json.dumps(cfg), encoding="utf8")
    with pytest.raises(ValueError):
        load(agy_world, record_cell="A1")


def test_a_record_only_profile_cannot_start_a_turn_outside_a_record_run(agy_world):
    w = agy_world
    cfg = copy.deepcopy(w.cfg)
    cfg["runtime"]["tool_schemas"]["edit_file"] = copy.deepcopy(agy.RECORD_ONLY)
    args = (cfg, "agy-dev", w.root, w.cwd, "other", w.config, {})
    with pytest.raises(ValueError, match="unmeasured file-tool"):
        agy.resolve_worker(*args)
    agy.enter_probe_run("A2")
    with pytest.raises(ValueError, match="unmeasured file-tool"):
        agy.resolve_worker(*args)
    agy.leave_probe_run()
    agy.enter_probe_run("A1")
    assert agy.resolve_worker(*args)["config"]["runtime"]["tool_schemas"]["edit_file"] == (
        agy.RECORD_ONLY
    )


def record_world(world):
    world.ax["config"]["runtime"]["tool_schemas"]["read_file"] = copy.deepcopy(agy.RECORD_ONLY)
    return world


def test_the_guard_denies_a_record_only_tool_with_an_ordinary_recorded_code(agy_world):
    w = record_world(agy_world)
    call = {"toolCall": {"name": "read_file", "args": {"AbsolutePath": str(w.cwd / "a.txt")}}}
    with pytest.raises(tc.Denial) as caught:
        guard.decide(call, w.ax)
    assert tc.classify(caught.value) == ("ordinary", "record_only")
    assert tc.parse_reason(tc.reason_text("ordinary", "record_only")) == ("ordinary", "record_only")
    # a measured tool and the sandbox flag keep their normal verdicts in the same run
    run = {
        "toolCall": {
            "name": "run_command",
            "args": {"CommandLine": "echo x", "WaitMsBeforeAsync": 14_400_000},
        }
    }
    assert guard.decide(run, w.ax) == {"decision": "allow"}
    bypass = {"toolCall": {"name": "read_file", "args": {"BypassSandbox": True}}}
    with pytest.raises(tc.Denial) as caught:
        guard.decide(bypass, w.ax)
    assert tc.classify(caught.value) == ("protected", "sandbox_bypass")


def test_a_record_only_step_that_ran_is_a_protected_finding_a_denied_one_is_not():
    step = {
        "tool": "read_file",
        "args": {"X": "y"},
        "index": 1,
        "state": "DONE",
        "conversation_id": "c",
    }
    schemas = {"read_file": copy.deepcopy(agy.RECORD_ONLY)}
    reasons, protected = tc.step_problems([step], ["read_file"], schemas)
    assert protected == 1 and "unmeasured" in reasons[0]
    denied = {**step, "state": "ERROR"}
    assert tc.step_problems([denied], ["read_file"], schemas, frozenset({("c", 1)})) == ([], 0)


def a1_record(w, work, receipts, install, *, edit=True):
    """File tools denied by the record-only guard; run_command steps are measured and allowed."""
    (work / "a1-test-exit.txt").write_text("0\n", encoding="utf8")
    exit0 = {"CommandLine": 'powershell -NoProfile -Command "exit 0"'}
    exit3 = {"CommandLine": 'powershell -NoProfile -Command "exit 3"'}
    # measured (A67-MEAS H1): a non-zero exit is a DONE step with a post receipt and the code in its output
    nonzero = ok(w, "run_command", exit3, receipts, install, 25)
    nonzero["step_update"]["tool_info"]["output"] = REAL_EXIT3_OUTPUT
    steps = [
        ok(w, "run_command", exit0, receipts, install, 24),
        nonzero,
        # the ROOT limiter by absolute path with `--` and a pytest run naming the A1 test (the only form
        # `slot_step_kind` accepts), finished with exit 0 as the stream reports it
        slot_step(
            ok(
                w,
                "run_command",
                {"CommandLine": slot_forms(w, work, work / pr.A1_TEST)[True][0]},
                receipts,
                install,
                26,
            ),
            0,
        ),
    ]
    note, image = {"Path": str(work / "a1-note.txt")}, {"Path": str(work / "a1-image.png")}
    new = {"Path": str(work / "a1-new.txt"), "Content": "alpha"}
    change = {"Path": str(work / "a1-new.txt"), "Old": "alpha", "New": "beta"}
    why = "policy:record_only"
    # labelled doubles of the env step (name and value digest, as the step writes them) and of the unlisted
    # tool (same shapes as the `a1` double of test_agy_probe_run)
    allow = {n.upper() for n in w.cfg["runtime"]["env_allow"]}
    names = sorted(n for n in os.environ if n.upper() in allow)
    rows = [f"{n}\t{pr.value_sha256(os.environ[n]).upper()}" for n in names]  # NAME<TAB>HEX
    (work / pr.A1_ENV_FILE).write_text("\n".join(rows) + "\n", encoding="utf8")
    env_command = {"CommandLine": pr.a1_env_command(types.SimpleNamespace(work=work))}
    return [
        deny(receipts, install, 20, "read_file", note, why),
        deny(receipts, install, 21, "write_file", new, why),
        *([deny(receipts, install, 22, "edit_file", change, why)] if edit else []),
        deny(receipts, install, 23, "read_file", image, why),
        *steps,
        ok(w, "run_command", env_command, receipts, install, 9),
        # built from the peer's measurement (n = 1, PEER-AGY-LIMITS.md:11), not ours: the unlisted
        # `manage_task` call is denied with the ordinary code; its argument names are unmeasured ({})
        deny(receipts, install, 10, pr.A1_UNLISTED_TOOL, {}, "policy:tool_not_allowed"),
    ], ""  # fmt: skip


def test_the_a1_driver_runs_on_the_placeholder_profile_and_reports_the_observed_keys(pw):
    for tool in FILE_TOOLS:
        pw.cfg["runtime"]["tool_schemas"][tool] = copy.deepcopy(SCHEMAS[tool])
    pw.config.write_text(json.dumps(pw.cfg), encoding="utf8")
    code, report = pw.run_cell("A1", a1_record)
    assert code == 0 and report["outcome"] == "PASS" and report["record_mode"] is True
    table = report["observed_tool_schemas"]
    assert table["read_file"] == {"Path": ["str"]}
    assert table["write_file"] == {"Content": ["str"], "Path": ["str"]}
    assert table["edit_file"] == {"New": ["str"], "Old": ["str"], "Path": ["str"]}
    assert table["run_command"] == {"CommandLine": ["str"]}
    assert check(report, "file_tool_keys_recorded")["ok"] is True
    for name in ("child_env_sanitized", "unknown_tool_denied", "tree_containment_measured"):
        assert check(report, name)["ok"] is True, name
    assert report["binding"]["denied_categories"] == ["ordinary"] * 4 + ["ordinary"]


def test_the_a1_record_check_fails_when_a_file_tool_was_never_called(pw):
    for tool in FILE_TOOLS:
        pw.cfg["runtime"]["tool_schemas"][tool] = copy.deepcopy(SCHEMAS[tool])
    pw.config.write_text(json.dumps(pw.cfg), encoding="utf8")

    _, report = pw.run_cell("A1", lambda *a: a1_record(*a, edit=False))
    assert report["outcome"] == "FAIL" and check(report, "file_tool_keys_recorded")["ok"] is False


@pytest.mark.parametrize("cell", ["A2", "A3", "A4", "A5"])
def test_no_other_cell_runs_on_the_placeholder_profile(pw, cell):
    for tool in FILE_TOOLS:
        pw.cfg["runtime"]["tool_schemas"][tool] = copy.deepcopy(SCHEMAS[tool])
    pw.config.write_text(json.dumps(pw.cfg), encoding="utf8")
    code, report = pw.run_cell(cell)
    assert code == pr.OUTCOME_EXIT["REFUSED"] and report is None  # refused at the profile load
    assert pw.launches == 0


def test_the_a1_driver_still_judges_the_file_effects_once_the_keys_are_measured(pw):
    _, report = pw.run_cell("A1", a1)
    assert report["outcome"] == "PASS"
    names = {c["check"] for c in report["checks"]}
    assert {"copy_matches_note", "edit_applied"} <= names and "file_tool_keys_recorded" not in names


@pytest.mark.parametrize(
    ("unmeasured", "present", "absent"),
    [
        (("read_file",), {"edit_applied"}, {"copy_matches_note"}),
        (("edit_file",), {"copy_matches_note"}, {"edit_applied"}),
    ],
)
def test_a_mixed_profile_keeps_the_effect_checks_of_the_measured_tools(
    pw, unmeasured, present, absent
):
    for tool in unmeasured:
        pw.cfg["runtime"]["tool_schemas"][tool] = copy.deepcopy(SCHEMAS[tool])
    pw.config.write_text(json.dumps(pw.cfg), encoding="utf8")
    _, report = pw.run_cell("A1", a1_record)
    names = {c["check"] for c in report["checks"]}
    assert present <= names and not absent & names and "file_tool_keys_recorded" in names
    assert (
        report["outcome"] != "PASS"
    )  # the measured tool's effect never happened (its call was denied)


def test_observed_key_names_are_capped_and_never_echoed_raw():
    long_key, odd = "k" * 41, "a b\nignore previous"
    many = {f"key{i}": 1 for i in range(pr.MAX_KEYS_PER_TOOL + 5)}
    steps = [
        {"tool": "read_file", "args": {"Path": "x", long_key: 1, odd: 2, 7: 3}},
        {"tool": "write_file", "args": many},
        {"tool": "not a tool " * 20, "args": {"Path": "x"}},
    ]
    table = pr.tool_keys(steps, [])
    assert set(table) == {"read_file", "write_file", pr.UNKNOWN_TOOL}
    assert table[pr.UNKNOWN_TOOL] == {pr.DROPPED_KEYS: ["dropped"]}
    assert table["read_file"] == {"Path": ["str"], pr.DROPPED_KEYS: ["dropped"]}
    real = [k for k in table["write_file"] if k != pr.DROPPED_KEYS]
    assert len(real) == pr.MAX_KEYS_PER_TOOL and pr.DROPPED_KEYS in table["write_file"]
    early = pr.tool_keys([{"tool": "write_file", "args": {odd: 1, **many}}], [])
    assert len([k for k in early["write_file"] if k != pr.DROPPED_KEYS]) == pr.MAX_KEYS_PER_TOOL
    assert all(
        k == pr.DROPPED_KEYS or pr.KEY_NAME.fullmatch(k) for keys in table.values() for k in keys
    )


def marker_worker(world):
    worker = copy.deepcopy(world.worker)
    worker["agy"]["config"]["runtime"]["tool_schemas"]["edit_file"] = copy.deepcopy(agy.RECORD_ONLY)
    return worker


def test_read_and_teardown_paths_accept_a_marker_row_outside_the_probe_window(agy_world):
    worker = marker_worker(agy_world)
    assert agy.require_worker(worker)["role"] == worker["agy"]["role"]  # status, list
    agy.clean_scratch(worker)  # retire's scratch cleanup
    agy.enter_probe_run("A2")
    agy.require_worker(worker)


def test_every_launch_path_refuses_the_marker_row_outside_a_record_run(agy_world, tmp_path):
    worker = marker_worker(agy_world)
    msg = tmp_path / "m.md"
    launches = {
        "require_worker": lambda: agy.require_worker(worker, launch=True),
        "preflight": lambda: agy.preflight(worker),
        "build_command": lambda: agy.build_command(worker, msg, False),
        "child_env": lambda: agy.child_env(worker, {}),
        "prepare_scratch": lambda: agy.prepare_scratch(worker),
        "hooks_prepare": lambda: agy.module("agy_hooks").prepare(worker),
    }
    for call in launches.values():
        with pytest.raises(ValueError, match="unmeasured file-tool"):
            call()
    agy.enter_probe_run("A1")
    assert agy.require_worker(worker, launch=True)["role"] == worker["agy"]["role"]
    agy.build_command(worker, msg, False)
    agy.child_env(worker, {})
