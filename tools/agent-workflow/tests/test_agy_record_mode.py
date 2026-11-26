"""A1 readiness: the file-tool argument names are measured by the probe record run, so the committed `<measured ...>`
placeholders load only there (as a deny-and-record marker) and are refused for every other use. Labelled fake agy
doubles only; no real agy, provider or network call."""

from __future__ import annotations

import copy
import json

import agy_guard as guard
import pytest
from test_agy_probe_run import COMMITTED, a1, bad_step, check, deny, ok
from test_agy_probe_run import pw as pw
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher

import agy_probe_run as pr
import agy_turn_check as tc

FILE_TOOLS = ("read_file", "write_file", "edit_file")
SCHEMAS = COMMITTED["runtime"]["tool_schemas"]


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
    run = {"toolCall": {"name": "run_command", "args": {"CommandLine": "echo x"}}}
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
    steps = [
        ok(w, "run_command", exit0, receipts, install, 24),
        bad_step(receipts, install, 25, "run_command", exit3),
        ok(w, "run_command", {"CommandLine": "test_slot.py -- pytest"}, receipts, install, 26),
    ]
    note, image = {"Path": str(work / "a1-note.txt")}, {"Path": str(work / "a1-image.png")}
    new = {"Path": str(work / "a1-new.txt"), "Content": "alpha"}
    change = {"Path": str(work / "a1-new.txt"), "Old": "alpha", "New": "beta"}
    why = "policy:record_only"
    return [
        deny(receipts, install, 20, "read_file", note, why),
        deny(receipts, install, 21, "write_file", new, why),
        *([deny(receipts, install, 22, "edit_file", change, why)] if edit else []),
        deny(receipts, install, 23, "read_file", image, why),
        *steps,
    ], ""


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
    assert report["binding"]["denied_categories"] == ["ordinary"] * 4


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
