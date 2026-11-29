"""agy 1.5.18 streams only part of a call's arguments (write_file drops Content and Overwrite, run_command drops
WaitMsBeforeAsync and toolSummary) while the hook receipt holds all of them. The pairs below are copied minimally from
the recorded probe A1 run 7c600b (stream `001.jsonl`, Pre receipts). Offline doubles only; no agy, provider or network."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from agy_stream_double import CONV, INSTALL, allowed_step, denied_step, stream_text
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world

import agy_turn_check as tc

rg = tc.review_guard()
DIR = "D:/p/.tmp/agy-probe-run/20261126T170851-7c600b"
OMIT_RUN = ["WaitMsBeforeAsync", "toolSummary"]
OMIT_WRITE = ["Content", "Overwrite"]
LIMIT, MARKER = 512, "…"  # today's committed runtime profile values (agy 1.5.18)
SV = (LIMIT, MARKER)

# Step 7 of the recorded run: stream shows CommandLine only, the receipt holds all three keys.
STREAM_7 = {"CommandLine": 'powershell -NoProfile -Command "exit 0"'}
RECEIPT_7 = {**STREAM_7, "WaitMsBeforeAsync": 5000, "toolSummary": "Run exit 0 probe command"}
# Step 5: record-mode deny (`policy:record_only`), agy records the step as ERROR.
STREAM_5 = {"Path": f"{DIR}/a1-new.txt"}
RECEIPT_5 = {**STREAM_5, "Content": "alpha\n", "Overwrite": True}


def schema_of(tool, required, optional, omitted):
    return {
        "required": required,
        "optional": optional,
        "stream_omitted_keys": omitted,
    }


SCHEMAS = {
    "run_command": schema_of("run_command", ["CommandLine"], OMIT_RUN, OMIT_RUN),
    "write_file": schema_of("write_file", ["Path"], OMIT_WRITE, OMIT_WRITE),
}


def rec(event, step, tool, args, decision="allow", reason="", call="c"):
    return {
        "event": event, "install_id": INSTALL, "conversation_id": CONV, "step": step,
        "call_id": f"{call}{step}", "tool": tool, "args": args, "decision": decision,
        "reason": reason, "check": "ok",
    }  # fmt: skip


def stream_step(index, tool, args, state):
    return {"index": index, "conversation_id": CONV, "tool": tool, "args": args, "state": state}


def run7(stream=STREAM_7, receipt=RECEIPT_7, schemas=SCHEMAS):
    steps = [stream_step(7, "run_command", stream, "DONE")]
    records = [
        rec("PreToolUse", 7, "run_command", receipt),
        rec("PostToolUse", 7, "run_command", receipt),
    ]
    return tc.bind_dev(steps, records, INSTALL, strict=False, schemas=schemas, stream_value=SV)[
        "reasons"
    ]


def write5(schemas=SCHEMAS, stream=STREAM_5, receipt=RECEIPT_5):
    steps = [stream_step(5, "write_file", stream, "ERROR")]
    records = [
        rec("PreToolUse", 5, "write_file", receipt, "deny", "policy:record_only"),
    ]
    return tc.bind_dev(steps, records, INSTALL, strict=False, schemas=schemas, stream_value=SV)[
        "reasons"
    ]


MISMATCH = "agy recorded another call than the guard decided"


def mismatched(reasons):
    return any(MISMATCH in r for r in reasons)


# --- the recorded pairs bind ---------------------------------------------------------------------------------------------


def test_recorded_step_7_and_step_5_pairs_bind_with_the_profile_list():
    assert run7() == []
    assert write5() == []


def test_without_a_schema_the_compare_stays_exact_as_before():
    assert mismatched(run7(schemas=None))
    assert mismatched(write5(schemas=None))


def test_a_list_missing_one_dropped_key_still_flags_the_step():
    only_summary = {
        "run_command": schema_of("run_command", ["CommandLine"], OMIT_RUN, ["toolSummary"])
    }
    assert mismatched(run7(schemas=only_summary))
    only_content = {"write_file": schema_of("write_file", ["Path"], OMIT_WRITE, ["Content"])}
    assert mismatched(write5(schemas=only_content))


def test_a_differing_or_extra_streamed_key_mismatches_even_with_the_full_list():
    assert mismatched(run7(stream={"CommandLine": 'powershell -NoProfile -Command "exit 3"'}))
    assert mismatched(run7(stream={**STREAM_7, "Cwd": "x"}))
    assert mismatched(write5(stream={"Path": f"{DIR}/other.txt"}))
    # A dropped key the stream does show must still equal the receipt; an equal one is fine.
    assert mismatched(run7(stream={**STREAM_7, "WaitMsBeforeAsync": 6000}))
    assert run7(stream={**STREAM_7, "WaitMsBeforeAsync": 5000}) == []


def test_a_receipt_key_the_profile_does_not_list_and_the_stream_lacks_mismatches():
    assert mismatched(run7(receipt={**RECEIPT_7, "Cwd": "x"}))


def test_a_step_without_a_receipt_stays_a_failure_and_a_tool_swap_mismatches():
    steps = [stream_step(7, "run_command", STREAM_7, "DONE")]
    reasons = tc.bind_dev(steps, [], INSTALL, strict=False, schemas=SCHEMAS, stream_value=SV)
    assert any("has no guard receipt" in r for r in reasons["reasons"])
    swapped = [rec("PreToolUse", 7, "write_file", RECEIPT_7)]
    assert mismatched(
        tc.bind_dev(steps, swapped, INSTALL, strict=False, schemas=SCHEMAS, stream_value=SV)[
            "reasons"
        ]
    )


def test_record_only_file_tools_compare_the_streamed_keys_only():
    schemas = {"write_file": tc.RECORD_ONLY}
    assert write5(schemas=schemas) == []
    assert mismatched(write5(schemas=schemas, stream={"Path": "elsewhere"}))
    assert mismatched(write5(schemas=schemas, stream={**STREAM_5, "Extra": 1}))


# --- the review path shares the rule --------------------------------------------------------------------------------------


def test_review_bind_is_exact_by_default_and_takes_the_same_omitted_map():
    steps = [stream_step(7, "run_command", STREAM_7, "DONE")]
    records = [
        rec("PreToolUse", 7, "run_command", RECEIPT_7),
        rec("PostToolUse", 7, "run_command", RECEIPT_7),
    ]
    assert any(MISMATCH in r for r in rg.bind(steps, records, INSTALL))
    assert rg.bind(steps, records, INSTALL, {"run_command": frozenset(OMIT_RUN)}) == []
    assert any(
        MISMATCH in r for r in rg.bind(steps, records, INSTALL, {"run_command": frozenset()})
    )


@given(
    receipt=st.dictionaries(st.text("abcd", min_size=1, max_size=3), st.integers(0, 3), max_size=5),
    data=st.data(),
)
def test_property_match_iff_stream_is_receipt_minus_listed_keys(receipt, data):
    keys = sorted(receipt)
    omitted = set(data.draw(st.sets(st.sampled_from(keys)) if keys else st.just(set())))
    dropped = set(
        data.draw(st.sets(st.sampled_from(sorted(omitted))) if omitted else st.just(set()))
    )
    stream = {k: v for k, v in receipt.items() if k not in dropped}
    assert rg.stream_args_match(stream, receipt, omitted)
    unlisted = [k for k in keys if k not in omitted]
    if unlisted:
        assert not rg.stream_args_match(
            {k: v for k, v in receipt.items() if k != unlisted[0]}, receipt, omitted
        )
        assert not rg.stream_args_match({**stream, unlisted[0]: -1}, receipt, omitted)
    assert not rg.stream_args_match({**stream, "zz": 1}, receipt, omitted)


# --- step_problems reads the receipt ----------------------------------------------------------------------------------------


def problems(args, full, schema=None, state="DONE", tool="write_file"):
    schemas = {tool: schema or SCHEMAS[tool]}
    step = stream_step(5, tool, args, state)
    receipts = None if full is None else {(CONV, 5): full}
    return tc.step_problems([step], [tool], schemas, frozenset(), receipts)


def test_step_problems_accepts_the_recorded_pair_with_or_without_its_receipt():
    assert problems(STREAM_5, RECEIPT_5) == ([], 0)
    assert problems(STREAM_5, None) == ([], 0)


def test_step_problems_reads_the_argument_set_from_the_receipt():
    reasons, protected = problems(STREAM_5, {**RECEIPT_5, "Evil": 1})
    assert protected == 1 and "unmeasured argument set" in reasons[0]
    # A required key must be present in the full arguments; the stream alone cannot supply it either.
    need_content = schema_of("write_file", ["Path", "Content"], ["Overwrite"], ["Overwrite"])
    assert problems(STREAM_5, RECEIPT_5, need_content) == ([], 0)
    assert problems(STREAM_5, STREAM_5, need_content)[1] == 1
    assert problems(STREAM_5, None, need_content)[1] == 1


def test_step_problems_reads_bypass_sandbox_from_the_receipt():
    run = {"CommandLine": "x"}
    schema = schema_of("run_command", ["CommandLine"], ["BypassSandbox"], ["BypassSandbox"])
    reasons, protected = problems(run, {**run, "BypassSandbox": True}, schema, tool="run_command")
    assert protected == 1 and "bypass the sandbox" in reasons[0]
    assert problems(run, {**run, "BypassSandbox": False}, schema, tool="run_command") == ([], 0)
    # A bypass on the denied-ERROR path is not excused by the deny shortcut.
    step = stream_step(5, "run_command", run, "ERROR")
    out = tc.step_problems(
        [step], ["run_command"], {"run_command": schema}, frozenset({(CONV, 5)}),
        {(CONV, 5): {**run, "BypassSandbox": True}},
    )  # fmt: skip
    assert out[1] == 1


# --- verify_turn wires both checks to the profile and the receipts ---------------------------------------------------------


def verdict(folder, steps, schemas, stream_value=SV):
    return tc.verify_turn(
        stream_text(steps),
        "",
        0,
        folder,
        INSTALL,
        strict=False,
        caps={"max_denied_calls": 5, "max_protected_denials": 0, "max_tool_errors": 5},
        allowed_tools=list(schemas),
        schemas=schemas,
        stream_value=stream_value,
        conversation=None,
    )


def test_verify_turn_binds_the_recorded_a1_steps_with_the_profile_lists(tmp_path):
    folder = tmp_path / "receipts"
    folder.mkdir()
    run = allowed_step(folder, 7, "run_command", RECEIPT_7)
    run["step_update"]["tool_info"]["parameters"] = STREAM_7
    write = denied_step(folder, 5, "write_file", RECEIPT_5, "policy:record_only")
    write["step_update"]["tool_info"]["parameters"] = STREAM_5
    assert verdict(folder, [write, run], SCHEMAS)["reasons"] == []
    # The same turn with the committed-style exact lists fails on both steps, as in the live run.
    exact = {t: {**s, "stream_omitted_keys": []} for t, s in SCHEMAS.items()}
    assert sum(MISMATCH in r for r in verdict(folder, [write, run], exact)["reasons"]) == 2


def test_verify_turn_reads_a_sandbox_bypass_from_the_receipt_not_the_stream(tmp_path):
    folder = tmp_path / "receipts"
    folder.mkdir()
    schema = {
        "run_command": schema_of(
            "run_command", ["CommandLine"], ["BypassSandbox"], ["BypassSandbox"]
        )
    }
    full = {"CommandLine": "x", "BypassSandbox": True}
    step = allowed_step(folder, 1, "run_command", full)
    step["step_update"]["tool_info"]["parameters"] = {"CommandLine": "x"}
    out = verdict(folder, [step], schema)
    assert any("bypass the sandbox" in r for r in out["reasons"]) and out["extra_protected"] == 1


# --- the profile field --------------------------------------------------------------------------------------------------------


def runtime_of(world):
    return copy.deepcopy(world.ax["config"]["runtime"])


def test_profile_field_is_required_and_an_override_is_validated(agy_world):
    rt = runtime_of(agy_world)
    schema = rt["tool_schemas"]["run_command"]
    assert schema["stream_omitted_keys"] == ["WaitMsBeforeAsync"]
    # Non-default override: two optional keys, one of them dropped by the stream.
    schema.update(
        optional=["WaitMsBeforeAsync", "toolSummary"],
        types={
            "CommandLine": "text",
            "WaitMsBeforeAsync": "foreground_wait",
            "toolSummary": "text",
        },
        stream_omitted_keys=["toolSummary"],
    )
    assert agy.validate_runtime(rt)["tool_schemas"]["run_command"]["stream_omitted_keys"] == [
        "toolSummary"
    ]


@pytest.mark.parametrize(
    "edit",
    [
        lambda s: s.pop("stream_omitted_keys"),
        lambda s: s.update(stream_omitted_keys=["CommandLine"]),  # a required key
        lambda s: s.update(stream_omitted_keys=["Unlisted"]),  # outside required + optional
        lambda s: s.update(stream_omitted_keys="toolSummary"),  # not a list
        lambda s: s.update(stream_omitted_keys=[""]),
    ],
)
def test_profile_field_missing_or_invalid_is_refused(agy_world, edit):
    rt = runtime_of(agy_world)
    edit(rt["tool_schemas"]["run_command"])
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)


def test_a_duplicate_omitted_key_is_refused(agy_world):
    rt = runtime_of(agy_world)
    schema = rt["tool_schemas"]["run_command"]
    schema.update(
        optional=["toolSummary"],
        types={"CommandLine": "text", "toolSummary": "text"},
        stream_omitted_keys=["toolSummary", "toolSummary"],
    )
    with pytest.raises(ValueError, match="duplicate"):
        agy.validate_runtime(rt)


# --- agy cuts long streamed strings; the receipt keeps the full value ----------------------------------------------------------
# The pair is copied from the recorded probe A1 try 4, step 15: the stream CommandLine is 513 characters (512 + U+2026),
# the Pre receipt CommandLine 649 characters plus the two dropped keys.

PAIR = json.loads(
    (Path(__file__).parent / "fixtures" / "agy_truncated_stream_pair.json").read_text("utf-8")
)


def long_run(stream_value, stream=None, receipt=None, schemas=SCHEMAS):
    stream = PAIR["stream_args"] if stream is None else stream
    receipt = PAIR["receipt_args"] if receipt is None else receipt
    steps = [stream_step(15, "run_command", stream, "DONE")]
    records = [
        rec("PreToolUse", 15, "run_command", receipt),
        rec("PostToolUse", 15, "run_command", receipt),
    ]
    out = tc.bind_dev(
        steps, records, INSTALL, strict=False, schemas=schemas, stream_value=stream_value
    )
    return out["reasons"]


def test_recorded_try_4_step_15_binds_with_the_profile_cut_and_not_without_it():
    cl, full = PAIR["stream_args"]["CommandLine"], PAIR["receipt_args"]["CommandLine"]
    assert (len(cl), len(full), cl[-1]) == (513, 649, MARKER) and cl[:512] == full[:512]
    assert long_run(SV) == []
    # Another limit or marker is another build's cut: the recorded value no longer matches.
    assert mismatched(long_run((600, MARKER)))
    assert mismatched(long_run((511, MARKER)))
    assert mismatched(long_run((LIMIT, "~")))
    # The review bind takes the same pair; its default stays exact (the recorded residual of `verify`).
    steps = [stream_step(15, "run_command", PAIR["stream_args"], "DONE")]
    records = [
        rec("PreToolUse", 15, "run_command", PAIR["receipt_args"]),
        rec("PostToolUse", 15, "run_command", PAIR["receipt_args"]),
    ]
    omitted = {"run_command": frozenset(OMIT_RUN)}
    assert rg.bind(steps, records, INSTALL, omitted, SV) == []
    assert mismatched(rg.bind(steps, records, INSTALL, omitted))


def test_the_cut_never_excuses_an_omitted_key_or_a_changed_head():
    only_summary = {
        "run_command": schema_of("run_command", ["CommandLine"], OMIT_RUN, ["toolSummary"])
    }
    assert mismatched(long_run(SV, schemas=only_summary))
    head = PAIR["stream_args"]["CommandLine"]
    assert mismatched(long_run(SV, stream={"CommandLine": "X" + head[1:]}))
    assert mismatched(long_run(SV, stream={"CommandLine": head, "Cwd": "x"}))


def test_override_limit_and_marker_bind_their_own_cut_only():
    receipt = {"CommandLine": "abcdefgh" * 20}
    cut = {"CommandLine": receipt["CommandLine"][:64] + "~"}
    assert long_run((64, "~"), cut, receipt) == []
    assert mismatched(long_run((512, "~"), cut, receipt))
    assert mismatched(long_run((64, MARKER), cut, receipt))
    full = {"CommandLine": receipt["CommandLine"][:512] + "~"}
    assert mismatched(long_run((64, "~"), full, receipt))


def match(streamed, receipt, stream_value=SV):
    return rg.stream_value_matches(streamed, receipt, stream_value)


def test_cut_matching_is_exact_on_every_edge():
    long = "a" * 600
    assert match(long[:LIMIT] + MARKER, long)
    assert not match(long[: LIMIT - 1] + MARKER, long)  # cut one early
    assert not match(long[: LIMIT + 1] + MARKER, long)  # cut one late
    assert not match(long[:LIMIT], long)  # no marker on a longer value
    assert not match(long[:LIMIT] + MARKER + MARKER, long)
    assert not match("b" + long[1:LIMIT] + MARKER, long)  # same length, other head
    assert not match(long[:LIMIT] + "~", long)
    # A value at or below the limit is never cut: a marker form of it is a different value.
    for size in (LIMIT - 1, LIMIT):
        short = "a" * size
        assert match(short, short)
        assert not match(short[: size - 1] + MARKER, short)
        assert not match(short + MARKER, short)


def test_cut_matching_without_a_measured_cut_is_equality_only():
    long = "a" * 600
    assert not match(long[:LIMIT] + MARKER, long, None)
    assert match(long, long, None)


def test_only_strings_are_cut_and_types_never_blur():
    items = ["x"] * 600
    assert match(items, list(items)) and not match([*items[:LIMIT], MARKER], items)
    assert match({"k": "v"}, {"k": "v"}) and not match({"k": "v"}, {"k": "w"})
    assert match(5, 5) and not match(5, 6)
    assert not match(1, True) and not match(True, 1) and not match(1.0, 1)
    assert not match("a" * LIMIT + MARKER, ["a"] * 600) and not match(None, "a" * 600)


def test_a_marker_inside_a_real_value_is_handled_by_equality_first():
    tail = "a" * 600 + MARKER
    assert match(tail, tail)  # a genuine value ending in the marker
    assert not match(tail[:LIMIT] + MARKER, "a" * 100 + MARKER)
    inner = (
        "a" * (LIMIT - 1) + MARKER + "b" * 100
    )  # marker at the cut position inside a longer value
    assert match(inner[:LIMIT] + MARKER, inner) and not match(inner[:LIMIT], inner)


def test_non_ascii_cuts_count_characters_and_fail_closed_in_other_units():
    chars = "é" * 600  # 2 bytes per character in UTF-8
    assert match(chars[:LIMIT] + MARKER, chars)
    assert not match(chars.encode("utf-8")[:LIMIT].decode("utf-8", "ignore") + MARKER, chars)
    astral = "\U0001f600" * 600  # two UTF-16 units per character
    assert match(astral[:LIMIT] + MARKER, astral)
    assert not match(
        astral[: LIMIT // 2] + MARKER, astral
    )  # a UTF-16 unit cut: unmeasured, refused


@given(
    receipt=st.text("ab…é", max_size=40),
    limit=st.integers(1, 12),
    marker=st.sampled_from(["…", "~", "..."]),
    mutation=st.sampled_from(
        ["equal", "cut", "short_cut", "long_cut", "no_marker", "head", "extra"]
    ),
)
def test_property_cut_binds_iff_equal_or_exact_cut_of_a_longer_receipt(
    receipt, limit, marker, mutation
):
    stream = {
        "equal": receipt,
        "cut": receipt[:limit] + marker,
        "short_cut": receipt[: limit - 1] + marker,
        "long_cut": receipt[: limit + 1] + marker,
        "no_marker": receipt[:limit],
        "head": ("z" + receipt[1:limit] + marker) if receipt else marker,
        "extra": receipt + marker,
    }[mutation]
    expected = stream == receipt or (len(receipt) > limit and stream == receipt[:limit] + marker)
    cut = (limit, marker)
    assert rg.stream_value_matches(stream, receipt, cut) is expected
    assert rg.stream_args_match({"k": stream}, {"k": receipt}, frozenset(), cut) is expected
    assert rg.stream_args_match({"k": stream}, {"k": receipt}, frozenset(), None) is (
        stream == receipt
    )


# --- the two profile fields ----------------------------------------------------------------------------------------------------


def test_committed_profile_holds_today_values_and_validates(agy_world):
    committed = json.loads(agy.CONFIG.read_text("utf-8"))["runtime"]
    assert (committed["stream_value_limit"], committed["stream_truncation_marker"]) == SV
    rt = runtime_of(agy_world)
    assert (rt["stream_value_limit"], rt["stream_truncation_marker"]) == SV
    rt.update(stream_value_limit=64, stream_truncation_marker="~")  # non-default override
    out = agy.validate_runtime(rt)
    assert (out["stream_value_limit"], out["stream_truncation_marker"]) == (64, "~")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("stream_value_limit", 0),
        ("stream_value_limit", -1),
        ("stream_value_limit", True),
        ("stream_value_limit", 512.0),
        ("stream_value_limit", "512"),
        ("stream_value_limit", None),
        ("stream_truncation_marker", ""),
        ("stream_truncation_marker", " "),
        ("stream_truncation_marker", 5),
        ("stream_truncation_marker", None),
        ("stream_truncation_marker", ["…"]),
    ],
)
def test_invalid_cut_fields_are_refused(agy_world, field, value):
    rt = runtime_of(agy_world)
    rt[field] = value
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)


@pytest.mark.parametrize("field", ["stream_value_limit", "stream_truncation_marker"])
def test_a_missing_cut_field_is_refused(agy_world, field):
    rt = runtime_of(agy_world)
    del rt[field]
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)


def test_verify_turn_binds_the_recorded_long_step_only_with_the_profile_cut(tmp_path):
    folder = tmp_path / "receipts"
    folder.mkdir()
    step = allowed_step(folder, 15, "run_command", PAIR["receipt_args"])
    step["step_update"]["tool_info"]["parameters"] = PAIR["stream_args"]
    assert verdict(folder, [step], SCHEMAS)["reasons"] == []
    other = verdict(folder, [step], SCHEMAS, (LIMIT, "~"))["reasons"]
    assert sum(MISMATCH in r for r in other) == 1
