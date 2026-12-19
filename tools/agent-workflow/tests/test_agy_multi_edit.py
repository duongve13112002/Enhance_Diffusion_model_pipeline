"""Offline guard, receipt and probe coverage for the measured edit_file list form."""

import copy
import json
import os

import agy_guard as guard
import codex_guard
import process_guard
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_agy_config import resolved
from test_agy_guard_v2 import evt, klass, receipts_of, run_hook
from test_agy_probe_run import COMMITTED, a1, bad_step_done, check, ok
from test_agy_probe_run import pw as pw
from test_agy_stream_omitted import INSTALL, SV, rec, stream_step
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher

import agy_probe_run as pr
import agy_turn_check as tc
import codex_hooks

SCHEMA = COMMITTED["runtime"]["tool_schemas"]["edit_file"]
EDIT = {"Target": "alpha", "Replacement": "beta"}
SECOND = {"Target": "first", "Replacement": "second"}
EDITS = [EDIT, SECOND]
ORDINARY = ("ordinary", "malformed_call")
UNKNOWN = ("protected", "unmeasured_key")
SPOOF = ("protected", "text_spoof")
TOOL = "edit_file"


def configure(cfg, **changes):
    cfg["runtime"]["tool_schemas"][TOOL] = {**copy.deepcopy(SCHEMA), **changes}


@pytest.fixture
def measured(agy_world):
    (agy_world.cwd / "README.md").write_bytes(b"alpha first")
    agy_world.ax, agy_world.worker = resolved(agy_world, configure)
    return agy_world


def decision(ax, args):
    try:
        assert guard.decide(evt(TOOL, args), ax) == {"decision": "allow"}
    except tc.Denial as exc:
        return tc.classify(exc)
    return ("allow", "")


@pytest.mark.parametrize(
    ("path", "fields", "expected"),
    [
        ("README.md", {"Edits": EDITS}, None),
        ("README.md", EDIT, None),
        ("README.md", {"Edits": [EDIT] * 8}, None),
        ("README.md", {"Edits": [dict(EDIT, Target=".git/path", Replacement="..\\x")]}, None),
        ("README.md", {"Edits": [dict(EDIT, Target="\ufeffa\r\nb\u202ee\u0301\r")]}, None),
        ("README.md", {"Edits": [dict(EDIT, Target=""), EDIT, EDIT, SECOND]}, None),
        ("README.md", {}, ORDINARY),
        ("README.md", {"Target": "alpha"}, ORDINARY),
        ("README.md", {"Edits": [], **EDIT}, ORDINARY),
        ("README.md", {"Edits": EDITS, **EDIT}, ORDINARY),
        ("README.md", {"Edits": EDITS, "Target": "alpha"}, ORDINARY),
        ("README.md", {"Edits": [EDIT] * 9}, ORDINARY),
        ("README.md", {"Edits": [EDIT, {"Replacement": "beta"}]}, ORDINARY),
        ("README.md", {"Edits": [{"Target": "alpha"}, {}]}, ORDINARY),
        (
            "README.md",
            {"Edits": [dict(EDIT, Target=bad) for bad in (None, {}, [], 7, True)]},
            ORDINARY,
        ),
        ("README.md", {"Edits": [["alpha", "beta"]]}, ORDINARY),
        ("README.md", {"Edits": EDIT}, ORDINARY),
        ("README.md", {"Edits": "alpha"}, ORDINARY),
        ("README.md", {"Edits": None}, ORDINARY),
        (None, {"Edits": EDITS}, ORDINARY),
        ("README.md", {"Edits": [{}, dict(EDIT, Mode="all")]}, UNKNOWN),
        ("README.md", {"Edits": [dict(EDIT, AllowMultiple=True)]}, UNKNOWN),
        ("README.md", {"Edits": [{"target": "alpha", "Replacement": "beta"}]}, UNKNOWN),
        ("README.md", {"Edits": [{"\u0422arget": "alpha", "Replacement": "beta"}]}, UNKNOWN),
        ("README.md", {"Edits": [{" Target": "alpha", "Replacement": "beta"}]}, UNKNOWN),
        ("README.md", {"Edits": [dict(EDIT, Path="other")]}, UNKNOWN),
        ("README.md", {"Edits": [dict(EDIT, AbsolutePath="other")]}, UNKNOWN),
        ("README.md", {"Edits": [dict(EDIT, File="other")]}, UNKNOWN),
        ("README.md", {"Edits": [dict(EDIT, TargetFile="other")]}, UNKNOWN),
        ("README.md", {"Edits": [dict(EDIT, BypassSandbox=False)]}, UNKNOWN),
        ("README.md", {"Edits": [None, dict(EDIT, Target="a\0b")]}, SPOOF),
        ("README.md", {"Edits": [EDIT, dict(EDIT, Replacement="\ud800"), SECOND]}, SPOOF),
        ("missing.txt", {"Edits": [dict(EDIT, Path="other")]}, UNKNOWN),
        ("missing.txt", {"Edits": EDITS}, ("ordinary", "edit_target_missing")),
        (".", {"Edits": EDITS}, ("ordinary", "dir_target")),
        (".git/protected", {"Edits": [None]}, ("protected", "protected_name")),
        ("outside", {"Edits": EDITS}, ("protected", "write_outside_grants")),
        ("read_only", {"Edits": EDITS}, ("protected", "profile_read_only")),
        ("hard_link", {"Edits": EDITS}, ("protected", "hard_link")),
        ("unc", {"Edits": EDITS}, ("protected", "unc_device")),
        ("README.md", {"Edits": [], "BypassSandbox": True}, ("protected", "sandbox_bypass")),
    ],
)
def test_multi_edit_decisions(measured, path, fields, expected):
    w = measured
    target = w.cwd / path if path is not None else None
    if path == "outside":
        target = w.root / "elsewhere.txt"
    elif path == "unc":
        target = r"\\invalid\share\file"
    elif path == "hard_link":
        os.link(w.cwd / "README.md", target)
    elif path == "read_only":
        w.ax["config"]["runtime"]["read_only_paths"].append("read_only")
    args = {**fields, **({"Path": str(target)} if target is not None else {})}
    assert decision(w.ax, args) == (expected or ("allow", ""))


SCALAR = st.one_of(
    st.none(), st.booleans(), st.integers(), st.text(), st.just("\0"), st.just("\ud800")
)
JSON = st.recursive(
    SCALAR,
    lambda child: st.one_of(st.lists(child), st.dictionaries(st.text(), child)),
    max_leaves=8,
)
ELEMENT = st.one_of(
    JSON,
    st.fixed_dictionaries({"Target": st.text(), "Replacement": st.text()}),
    st.dictionaries(st.sampled_from(["Target", "Replacement", "target", "Path"]), JSON),
)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.one_of(JSON, st.lists(ELEMENT, max_size=10)))
def test_list_only_admits_exact_text_pairs_and_preserves_protected_veto(measured, edits):
    result = decision(measured.ax, {"Path": str(measured.cwd / "README.md"), "Edits": edits})
    want = ORDINARY
    if isinstance(edits, list) and 1 <= len(edits) <= SCHEMA["bounds"]["Edits"]:
        objects = [entry for entry in edits if isinstance(entry, dict)]
        names = {"Target", "Replacement"}
        if any(set(entry) - names for entry in objects):
            assert result in {UNKNOWN, SPOOF}
            return
        if any(
            "\0" in value or any("\ud800" <= ch <= "\udfff" for ch in value)
            for entry in objects
            for value in entry.values()
            if isinstance(value, str)
        ):
            want = SPOOF
        elif len(objects) == len(edits) and all(
            set(entry) == names and all(isinstance(value, str) for value in entry.values())
            for entry in objects
        ):
            want = ("allow", "")
    assert result == want


@pytest.mark.parametrize(
    ("raw", "size", "depth"),
    [
        (b'{"Edits":[{"Target":"a","Target":"b"}]}', 128, 8),
        (b'{"Edits":[],"Edits":[]}', 128, 8),
        (b'{"Edits":[{"Replacement":"' + b"x" * 1024 + b'"}]}', 128, 8),
        (b'{"Edits":' + b"[" * 20 + b"null" + b"]" * 20 + b"}", 128, 8),
    ],
)
def test_batch_parser_bounds_and_duplicate_keys(raw, size, depth):
    with pytest.raises(ValueError) as exc:
        agy.strict_json(raw, size, depth)
    assert klass(exc) == ("guard_error", "untyped")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("bounds", None),
        ("bounds", {}),
        ("bounds", {"Edits": 0}),
        ("bounds", {"Edits": True}),
        ("bounds", {"Edits": -1}),
        ("bounds", {"Edits": "8"}),
        ("bounds", {"Edits": 8, "Other": 1}),
        ("types", {**SCHEMA["types"], "Edits": "text"}),
        ("types", {**SCHEMA["types"], "Edits": []}),
        ("types", {**SCHEMA["types"], "Edits": "bounded_int"}),
        ("types", {**SCHEMA["types"], "Replacement": "path"}),
        ("stream_omitted_keys", ["Target", "Replacement"]),
    ],
)
def test_invalid_edit_profile_is_refused_at_load(agy_world, field, value):
    def mutate(cfg):
        configure(cfg, **{field: value})
        if value is None:
            cfg["runtime"]["tool_schemas"][TOOL].pop(field)

    with pytest.raises(ValueError, match=r"Edits|bounds|argument type"):
        resolved(agy_world, mutate)


def test_edit_bound_override_controls_admission(measured):
    assert SCHEMA["bounds"] == {"Edits": 8}
    ax, _ = resolved(measured, lambda cfg: configure(cfg, bounds={"Edits": 1}))
    path = str(measured.cwd / "README.md")
    assert decision(ax, {"Path": path, "Edits": [EDIT]}) == ("allow", "")
    assert decision(ax, {"Path": path, "Edits": EDITS}) == ORDINARY
    assert agy.digest(ax["config"]) != agy.digest(measured.ax["config"])


def test_multi_edit_respects_report_only_grants(agy_world):
    report = agy_world.cwd / "tasks/AGY_REVIEW.md"
    report.parent.mkdir()
    report.write_bytes(b"alpha first")

    def readonly(cfg):
        configure(cfg)
        cfg["roles"]["agy-dev"].update(access="readonly", report_paths=["tasks/AGY_REVIEW.md"])

    ax, _ = resolved(agy_world, readonly)
    assert decision(ax, {"Path": str(report), "Edits": EDITS}) == ("allow", "")
    assert decision(ax, {"Path": str(agy_world.cwd / "other.txt"), "Edits": EDITS}) == (
        "protected",
        "write_outside_grants",
    )


@pytest.mark.parametrize("extra", [False, True])
def test_pre_receipt_carries_full_edit_list(measured, monkeypatch, extra):
    edits = [EDIT, {**SECOND, **({"Path": "other"} if extra else {})}]
    args = {"Path": str(measured.cwd / "README.md"), "Edits": edits}
    policy, code = run_hook(measured, monkeypatch, "PreToolUse", TOOL, args)
    [pre] = receipts_of(policy)
    assert pre["args"] == args
    assert (code, pre["decision"], pre["reason"]) == (
        (7, "deny", "protected:unmeasured_key") if extra else (0, "allow", "")
    )


@pytest.mark.parametrize(
    "case", ["omitted", "unlisted", "single", "truncated", "path", "post", "missing", "denied"]
)
def test_edit_stream_and_receipts_bind_exactly(case):
    path = {"Path": "/work/a.txt"}
    args = {**path, "Edits": EDITS}
    shown = {
        "single": {**path, **EDIT},
        "truncated": {**path, "Edits": [dict(EDIT, Replacement="b…"), SECOND]},
        "path": {"Path": "/work/b.txt"},
    }.get(case, path)
    schema = {**SCHEMA, **({"stream_omitted_keys": []} if case == "unlisted" else {})}
    pre = rec("PreToolUse", 1, TOOL, args)
    post = rec("PostToolUse", 1, TOOL, {**args, "Edits": EDITS[::-1]} if case == "post" else args)
    records = [pre, post] if case != "missing" else [pre]
    if case == "denied":
        pre.update(decision="deny", reason="protected:unmeasured_key")
        records = [pre]
    report = tc.bind_dev(
        [stream_step(1, TOOL, shown, "DONE")],
        records,
        INSTALL,
        strict=False,
        schemas={TOOL: schema},
        stream_value=SV,
    )
    assert bool(report["reasons"]) is (case != "omitted")


@pytest.mark.parametrize(
    "case", ["passed", "single", "one_entry", "one_effect", "wrong_bytes", "missing_post"]
)
def test_a1_requires_two_edits_and_exact_final_bytes(pw, case):
    configure(pw.cfg)
    pw.config.write_text(json.dumps(pw.cfg), encoding="utf8")

    def scenario(w, work, receipts, install):
        events, stream = a1(w, work, receipts, install, edit=False)
        single_args = {"Path": str(work / "a1-new.txt"), **EDIT}
        events.append(ok(w, TOOL, single_args, receipts, install, 4))
        batch_file = work / pr.A1_BATCH_FILE
        batch_file.write_bytes(
            {"one_effect": b"one second", "wrong_bytes": b"one two\n"}.get(case, b"one two")
        )
        if case != "single":
            edits = pr.A1_BATCH_EDITS[:1] if case == "one_entry" else pr.A1_BATCH_EDITS
            args = {"Path": str(batch_file), "Edits": edits}
            if case == "missing_post":
                events.append(bad_step_done(w, TOOL, args, receipts, install, 42))
            else:
                events.append(ok(w, TOOL, args, receipts, install, 42))
        return events, stream

    _, report = pw.run_cell("A1", scenario)
    multi = check(report, "multi_edit_applied")
    if case == "passed":
        assert multi["ok"] is True and report["outcome"] == "PASS"
    else:
        assert multi["ok"] is None and "not exercised" in multi["detail"]
        assert report["outcome"] != "PASS"


def test_multi_edit_is_isolated_from_codex_and_process_guards(measured):
    args = {"Path": str(measured.cwd / "README.md"), "Edits": EDITS}
    event = {"tool_name": TOOL, "tool_input": args}

    def check_other_guards():
        with pytest.raises(codex_guard.ToolNotAllowedError):
            codex_guard.check_tool(event, {"allowed_tools": codex_hooks.TOOLS})
        # Classify only. Never execute either command.
        assert process_guard.classify("pkill python") is not None
        assert process_guard.classify("echo hello") is None

    check_other_guards()
    assert decision(measured.ax, args) == ("allow", "")
    check_other_guards()
    assert tc.RECORD_ONLY == agy.RECORD_ONLY == {"record_only": True}
