"""Decision 722 build attempt 1: stream/receipt binding, deny accounting, tree diff, early stop. Offline doubles only."""

from __future__ import annotations

import json
import os
import random
import subprocess
import uuid
from types import SimpleNamespace

import pytest
from agy_stream_double import (
    CONV,
    INSTALL,
    allowed_step,
    denied_step,
    step_event,
    stream_text,
    write_post,
    write_pre,
)
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher

tc = agy.module("agy_turn_check")
# Labelled test fixture for the profile-supplied result-head caps (no source default exists).
tc.configure_head(300, 100, 8)

SCHEMAS = {
    "read_file": {"required": ["AbsolutePath"], "optional": [], "stream_omitted_keys": []},
    "write_file": {
        "required": ["TargetFile", "CodeContent"],
        "optional": [],
        "stream_omitted_keys": [],
    },
    "edit_file": {
        "required": ["TargetFile", "TargetContent", "ReplacementContent"],
        "optional": [],
        "stream_omitted_keys": [],
    },
    "run_command": {
        "required": ["CommandLine"],
        "optional": ["WaitMsBeforeAsync"],
        "stream_omitted_keys": ["WaitMsBeforeAsync"],
    },
}
CAPS = {
    "max_denied_calls": 3,
    "max_protected_denials": 0,
    "max_tool_errors": 2,
    "max_missing_reads": 8,
}
READ = {"AbsolutePath": "x.md"}
MEASURED_BUILD = "1f9bb9c4f41f20af8dd1f9abedbc9d05c11c52c0cdcd84f8eba17f444a2dc826"
NOT_FOUND = {"type": "TOOL_ERROR", "message": "file does not exist"}


@pytest.fixture
def receipts(tmp_path):
    folder = tmp_path / "receipts"
    folder.mkdir()
    return folder


def verify(
    folder,
    text,
    *,
    strict=False,
    caps=CAPS,
    conversation=None,
    exit_code=0,
    stderr="",
    install=INSTALL,
    build_sha256=None,
):
    return tc.verify_turn(
        text, stderr, exit_code, folder, install, strict=strict, caps=caps,
        allowed_tools=list(SCHEMAS), schemas=SCHEMAS, stream_value=(512, "…"), conversation=conversation,
        build_sha256=build_sha256,
    )  # fmt: skip


def has(verdict, text):
    return any(text in r for r in verdict["reasons"])


def test_complete_turn_has_no_reasons(receipts):
    steps = [allowed_step(receipts, i, "read_file", READ) for i in (1, 2)]
    assert verify(receipts, stream_text(steps))["reasons"] == []


def test_two_guard_receipts_for_one_step_are_incomplete(receipts):
    write_pre(receipts, 1, "read_file", READ, call="first")
    write_pre(receipts, 1, "read_file", READ, call="second")
    write_post(receipts, 1, "read_file", READ, call="first")
    verdict = verify(receipts, stream_text([step_event(1, "read_file", READ)]))
    assert has(verdict, "step 1 has two guard receipts")


def test_post_receipt_cannot_vouch_for_a_denied_call(receipts):
    """A Post receipt that repeats a denied Pre call must not read as an allowed call, even when the step is not DONE."""
    write_pre(receipts, 1, "read_file", READ, decision="deny", reason="policy:dir_target")
    write_post(receipts, 1, "read_file", READ)
    verdict = verify(receipts, stream_text([step_event(1, "read_file", READ, state="ERROR")]))
    assert has(verdict, "without a matching allow")


def test_bind_dev_turn_rejects_reused_call_id_and_foreign_install(receipts):
    steps = [allowed_step(receipts, i, "read_file", READ, call="same") for i in (1, 2)]
    assert has(verify(receipts, stream_text(steps)), "two guard receipts")
    other = receipts.parent / "other"
    other.mkdir()
    steps = [allowed_step(other, 1, "read_file", READ, install="f" * 32)]
    assert has(verify(other, stream_text(steps)), "another launch")


def test_resumed_turn_replayed_steps_need_own_receipts(receipts):
    steps = [step_event(1, "read_file", READ), allowed_step(receipts, 2, "read_file", READ)]
    assert has(
        verify(receipts, stream_text(steps), conversation=CONV), "tool step 1 has no guard receipt"
    )
    assert has(
        verify(
            receipts,
            stream_text(steps[1:], conv="22222222-2222-4222-8222-222222222222"),
            conversation=CONV,
        ),
        "another conversation",
    )


def test_killed_hook_leaves_incomplete_not_complete(receipts):
    steps = [allowed_step(receipts, 1, "read_file", READ)]
    (receipts / ("PreToolUse-" + "0" * 32 + ".tmp")).write_text("{", encoding="utf8")
    assert has(verify(receipts, stream_text(steps)), "unexpected entry")


def test_hook_crash_is_missing_receipt_incomplete(receipts):
    verdict = verify(receipts, stream_text([step_event(1, "read_file", READ)]))
    assert has(verdict, "the hook did not run") and verdict["denies"] == []


def test_done_step_after_deny_is_incomplete_and_protected(receipts):
    step = denied_step(
        receipts,
        1,
        "write_file",
        {"TargetFile": "a", "CodeContent": "b"},
        "policy:dir_target",
        state="DONE",
    )
    verdict = verify(receipts, stream_text([step]))
    assert (
        has(verdict, "fail open") and ("protected", "fail_open", "write_file") in verdict["denies"]
    )
    assert has(verdict, "protected denial")


def test_ordinary_denies_are_counted_within_cap_and_strict_roles_refuse_any(receipts):
    args = {"TargetFile": "a", "CodeContent": "b"}
    steps = [denied_step(receipts, i, "write_file", args, "policy:dir_target") for i in (1, 2, 3)]
    ok = verify(receipts, stream_text(steps))
    assert ok["reasons"] == [] and len(ok["denies"]) == 3
    steps.append(denied_step(receipts, 4, "write_file", args, "policy:dir_target"))
    assert has(verify(receipts, stream_text(steps)), "exceed max_denied_calls 3")
    folder = receipts.parent / "strict"
    folder.mkdir()
    one = denied_step(folder, 1, "write_file", args, "policy:dir_target")
    assert has(verify(folder, stream_text([one]), strict=True), "the guard denied 1 tool call")


def test_untyped_or_forged_reason_is_protected_not_ordinary(receipts):
    args = {"TargetFile": "a", "CodeContent": "b"}
    for reason in (
        "guard error: ValueError",
        "ordinary:made_up",
        "",
        "protected:write_outside_grants",
    ):
        folder = receipts.parent / uuid.uuid4().hex
        folder.mkdir()
        verdict = verify(folder, stream_text([denied_step(folder, 1, "write_file", args, reason)]))
        assert has(verdict, "protected denial"), reason


def test_strict_roles_retry_a_bound_wait_rejection_within_the_existing_cap(receipts):
    args = {"CommandLine": "echo x", "WaitMsBeforeAsync": 1}
    retry = denied_step(receipts, 1, "run_command", args, "policy:foreground_wait")
    control = allowed_step(receipts, 2, "run_command", {**args, "WaitMsBeforeAsync": 14_400_000})
    denied = {"tool": "run_command", "args": args}
    caps = {**CAPS, "max_denied_calls": 1}
    verdict = verify(
        receipts, stream_text([retry, control], denied=[denied]), strict=True, caps=caps
    )
    assert verdict["reasons"] == []
    assert verdict["denies"] == [("ordinary", "foreground_wait", "run_command")]
    verdict = verify(
        receipts, stream_text([retry, control], denied=[denied, denied]), strict=True, caps=caps
    )
    assert verdict["extra_protected"] == 1
    retry2 = denied_step(receipts, 3, "run_command", args, "policy:foreground_wait")
    over = verify(receipts, stream_text([retry, control, retry2]), strict=True, caps=caps)
    assert has(over, "exceed max_denied_calls 1")


@given(
    args=st.one_of(
        st.just({"Action": "list"}),
        st.dictionaries(
            st.sampled_from(["Action", "action", "TaskId", "BypassSandbox"]),
            st.one_of(st.none(), st.booleans(), st.text(), st.just("list")),
        ),
    ),
    state=st.sampled_from(["DONE", "ERROR", "ACTIVE"]),
)
def test_manage_task_wire_form_is_exact_even_for_a_denied_step(args, state):
    step = {
        "tool": "manage_task",
        "args": args,
        "state": state,
        "conversation_id": "a",
        "index": 1,
    }
    reasons, count = tc.step_problems(
        [step],
        ["manage_task"],
        {},
        frozenset({("a", 1)}),
        manage_task_label="not_blockable_1.5.25",
    )
    assert (not reasons and count == 0) == (args == {"Action": "list"})


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "non-list action",
        "malformed parameters",
        "parameters changed",
        "missing pre",
        "wrong tool",
        "wrong args",
        "ungranted role",
        "ungranted build",
        "receipt without step",
        "foreign receipt",
        "foreign receipt only",
        "missing post",
        "duplicate pre",
        "guard deny only",
        "ungranted deny only",
        "result denial only",
        "unrelated denial",
    ],
)
def test_manage_task_stop_requires_a_granted_and_bound_list_call(receipts, fault):
    tool = "manage_task"
    args = {"Action": "list"}
    step = step_event(1, tool, args)
    events = [step]
    denied = None
    if fault == "non-list action":
        events = [step_event(1, tool, {"Action": "cancel"})]
    elif fault == "malformed parameters":
        step["step_update"]["tool_info"]["parameters"] = None
    elif fault == "parameters changed":
        events = [step_event(1, tool, args, state="ACTIVE"), step_event(1, tool, {})]
    elif fault == "wrong tool":
        allowed_step(receipts, 1, "read_file", args)
    elif fault == "wrong args":
        allowed_step(receipts, 1, tool, {"Action": "list", "extra": True})
    elif fault in {"foreign receipt", "foreign receipt only"}:
        allowed_step(receipts, 1, tool, args, install="b" * 32)
        if fault == "foreign receipt only":
            events = []
    elif fault in {"guard deny only", "ungranted deny only"}:
        events = []
        reason = (
            "protected:manage_task_action"
            if fault == "guard deny only"
            else "policy:tool_not_allowed"
        )
        write_pre(receipts, 1, tool, args, decision="deny", reason=reason)
    elif fault == "result denial only":
        events = []
        denied = [{"tool": tool, "args": args}]
    elif fault == "unrelated denial":
        events.append(denied_step(receipts, 2, "read_file", READ, "policy:dir_target"))
        allowed_step(receipts, 1, tool, args)
    elif fault != "missing pre":
        write_pre(receipts, 1, tool, args)
        if fault != "missing post":
            write_post(receipts, 1, tool, args)
        if fault == "receipt without step":
            events = []
        elif fault == "duplicate pre":
            write_pre(receipts, 1, tool, args, call="duplicate")

    verdict = tc.verify_turn(
        stream_text(events, denied=denied),
        "",
        0,
        receipts,
        INSTALL,
        strict=False,
        caps=CAPS,
        allowed_tools=list(SCHEMAS) if fault == "ungranted role" else [*SCHEMAS, tool],
        schemas=SCHEMAS,
        stream_value=(512, "…"),
        conversation=CONV,
        manage_task_label=None if fault == "ungranted build" else "test residual label",
    )
    if fault in {None, "unrelated denial"}:
        assert verdict["reasons"] == []
        assert verdict["accepted_residuals"] == ["manage_task: test residual label"]
    elif fault == "foreign receipt only":
        assert has(verdict, "a receipt from another launch")
        assert tc.MANAGE_TASK_STOP not in verdict["reasons"]
    else:
        assert tc.MANAGE_TASK_STOP in verdict["reasons"]
        assert verdict["accepted_residuals"] == []


def test_wait_type_drift_between_receipts_or_stream_updates_breaks_binding(receipts):
    args = {"CommandLine": "echo x", "WaitMsBeforeAsync": 14_400_000}
    drift = {**args, "WaitMsBeforeAsync": 14_400_000.0}
    write_pre(receipts, 1, "run_command", args)
    write_post(receipts, 1, "run_command", drift)
    verdict = verify(receipts, stream_text([step_event(1, "run_command", args)]))
    assert has(verdict, "without a matching allow")
    events = [
        step_event(1, "run_command", args, state="ACTIVE"),
        step_event(1, "run_command", drift),
    ]
    assert has(verify(receipts, stream_text(events)), "changes its tool or arguments")


def test_unmatched_denied_actions_count_as_protected(receipts):
    steps = [allowed_step(receipts, 1, "read_file", READ)]
    verdict = verify(receipts, stream_text(steps, denied=[{"tool": "x"}]))
    assert has(verdict, "denied action(s) agy made itself") and verdict["extra_protected"] == 1
    assert has(verdict, "protected denial")
    folder = receipts.parent / "matched"
    folder.mkdir()
    args = {"TargetFile": "a", "CodeContent": "b"}
    step = denied_step(folder, 1, "write_file", args, "policy:dir_target")
    entry = {"tool": "write_file", "args": args}  # one entry consumes exactly one Pre deny receipt
    assert verify(folder, stream_text([step], denied=[entry]))["reasons"] == []
    assert has(
        verify(receipts, stream_text(steps, denied=[{"a": 1}]), strict=True),
        "denied action in its result",
    )


def failed_step(index, tool="read_file", args=READ, error=NOT_FOUND):
    event = step_event(index, tool, args, state="ERROR")
    event["step_update"]["tool_info"]["error"] = error
    return event


@pytest.mark.parametrize("active_first", [False, True])
@pytest.mark.parametrize("strict", [False, True])
def test_exact_missing_read_uses_its_own_counter(receipts, active_first, strict):
    events = [step_event(1, "read_file", READ, state="ACTIVE")] if active_first else []
    allowed_step(receipts, 1, "read_file", READ)
    verdict = verify(
        receipts,
        stream_text([*events, failed_step(1)]),
        strict=strict,
        build_sha256=MEASURED_BUILD,
    )
    assert verdict["reasons"] == []
    assert verdict["errors"] == []
    assert verdict["missing_reads"] == 1
    assert "tool errors: 0; missing reads: 1" in tc.render_head(verdict, [], [], 4000)


@pytest.mark.parametrize("strict", [False, True])
def test_role_missing_read_override_sets_the_exact_boundary(agy_world, receipts, strict):
    for index in (1, 2):
        allowed_step(receipts, index, "read_file", READ)
    text = stream_text([failed_step(1), failed_step(2)])
    role = agy_world.cfg["roles"]["agy-review"]
    for cap in (0, 1, 2):
        override = {**role, "max_missing_reads": cap}
        agy.validate_role(override)
        caps = {key: override[key] for key in CAPS}
        verdict = verify(receipts, text, strict=strict, caps=caps, build_sha256=MEASURED_BUILD)
        assert verdict["missing_reads"] == 2 and verdict["errors"] == []
        assert verdict["reasons"] == (
            [f"2 missing reads exceed max_missing_reads {cap}"] if cap < 2 else []
        )


@pytest.mark.parametrize("value", [-1, True, False, "8", 8.0, None, []])
def test_role_refuses_invalid_missing_read_budget(agy_world, value):
    role = {**agy_world.cfg["roles"]["agy-review"], "max_missing_reads": value}
    with pytest.raises(ValueError, match="max_missing_reads"):
        agy.validate_role(role)


def test_role_refuses_omitted_missing_read_budget(agy_world):
    role = dict(agy_world.cfg["roles"]["agy-review"])
    role.pop("max_missing_reads")
    with pytest.raises(ValueError, match="max_missing_reads"):
        agy.validate_role(role)


def test_committed_roles_declare_missing_read_budget():
    profile = json.loads(agy.CONFIG.read_text(encoding="utf-8"))
    for role in profile["roles"].values():
        assert type(role["max_missing_reads"]) is int
        assert role["max_missing_reads"] == 8


@pytest.mark.parametrize(
    "error",
    [
        {"type": "TOOL_ERROR", "message": "permission denied"},
        {"type": "TOOL_ERROR", "message": "FILE DOES NOT EXIST"},
        {"type": "TOOL_ERROR", "message": "file does not exist."},
        {"type": "TOOL_ERROR", "message": "file does not exist "},
        {"type": "TOOL_ERROR", "message": "file does not ex\u0456st"},
        {"type": "OTHER_ERROR", "message": "file does not exist"},
        {"type": "TOOL_ERROR", "message": "file does not exist", "code": "other"},
        {"message": "file does not exist"},
        {"type": "TOOL_ERROR"},
        "file does not exist",
        ["TOOL_ERROR", "file does not exist"],
        None,
    ],
)
def test_other_read_errors_remain_strict(receipts, error):
    allowed_step(receipts, 1, "read_file", READ)
    verdict = verify(
        receipts,
        stream_text([failed_step(1, error=error)]),
        strict=True,
        build_sha256=MEASURED_BUILD,
    )
    assert verdict["missing_reads"] == 0
    assert verdict["errors"] == [("read_file", "x.md")]
    assert has(verdict, "strict role")


@pytest.mark.parametrize("build", [None, "0" * 64, "1f9bb9c4"])
def test_only_the_measured_full_build_can_classify_a_missing_read(receipts, build):
    allowed_step(receipts, 1, "read_file", READ)
    verdict = verify(receipts, stream_text([failed_step(1)]), strict=True, build_sha256=build)
    assert verdict["missing_reads"] == 0
    assert has(verdict, "strict role")


def test_measured_build_refuses_missing_verdict_cap(receipts):
    caps = {key: value for key, value in CAPS.items() if key != "max_missing_reads"}
    verdict = verify(receipts, stream_text([]), caps=caps, build_sha256=MEASURED_BUILD)
    assert verdict["reasons"] == ["missing required verdict cap max_missing_reads"]


@pytest.mark.parametrize(
    "case",
    [
        "pre_missing",
        "pre_denied",
        "pre_args",
        "pre_foreign",
        "post_missing",
        "post_call",
        "post_args",
        "post_foreign",
        "post_check",
        "active",
        "absent_error",
    ],
)
def test_missing_read_requires_terminal_error_and_bound_allow_and_post(receipts, case):
    events = [failed_step(1)]
    if case == "pre_denied":
        events = [denied_step(receipts, 1, "read_file", READ, "policy:tool_not_allowed")]
        events[0]["step_update"]["tool_info"]["error"] = NOT_FOUND
    elif case != "pre_missing":
        write_pre(
            receipts,
            1,
            "read_file",
            {"AbsolutePath": "other.md"} if case == "pre_args" else READ,
            install="b" * 32 if case == "pre_foreign" else INSTALL,
        )
    if case not in ("pre_denied", "pre_missing", "post_missing"):
        write_post(
            receipts,
            1,
            "read_file",
            {"AbsolutePath": "other.md"} if case == "post_args" else READ,
            call="different-call" if case == "post_call" else None,
            install="b" * 32 if case == "post_foreign" else INSTALL,
            check="post check failed" if case == "post_check" else "ok",
        )
    if case == "active":
        events[0]["step_update"]["state"] = "ACTIVE"
    if case == "absent_error":
        events[0]["step_update"]["tool_info"].pop("error")
    verdict = verify(receipts, stream_text(events), strict=True, build_sha256=MEASURED_BUILD)
    assert verdict["missing_reads"] == 0
    assert verdict["reasons"]
    if case in ("post_missing", "absent_error"):
        assert has(verdict, "strict role")


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("write_file", {"TargetFile": "missing/file.txt", "CodeContent": "b"}),
        (
            "edit_file",
            {"TargetFile": "missing/file.txt", "TargetContent": "a", "ReplacementContent": "b"},
        ),
        ("run_command", {"CommandLine": "labelled command double"}),
    ],
)
def test_non_read_errors_never_use_missing_read_budget(receipts, tool, args):
    allowed_step(receipts, 1, tool, args)
    verdict = verify(
        receipts,
        stream_text([failed_step(1, tool, args)]),
        strict=True,
        build_sha256=MEASURED_BUILD,
    )
    assert verdict["missing_reads"] == 0
    assert [error[0] for error in verdict["errors"]] == [tool]
    assert has(verdict, "strict role")


def test_completed_read_and_command_do_not_use_the_missing_read_budget(receipts):
    read = allowed_step(receipts, 1, "read_file", READ)
    read["step_update"]["tool_info"]["error"] = NOT_FOUND
    command = allowed_step(receipts, 2, "run_command", {"CommandLine": "command output double"})
    command["step_update"]["tool_info"]["result"] = {"exit_code": 1}
    verdict = verify(
        receipts, stream_text([read, command]), strict=True, build_sha256=MEASURED_BUILD
    )
    assert verdict["missing_reads"] == 0
    assert verdict["reasons"] == verdict["errors"] == []


def test_missing_reads_do_not_change_the_counted_tool_error_cap(receipts):
    allowed_step(receipts, 1, "read_file", READ)
    allowed_step(receipts, 2, "read_file", READ)
    denied_read = failed_step(2, error={"type": "TOOL_ERROR", "message": "permission denied"})
    verdict = verify(
        receipts,
        stream_text([failed_step(1), denied_read]),
        build_sha256=MEASURED_BUILD,
        caps={**CAPS, "max_tool_errors": 0},
    )
    assert verdict["missing_reads"] == 1
    assert verdict["errors"] == [("read_file", "x.md")]
    assert verdict["reasons"] == ["1 tool errors exceed max_tool_errors 0"]


@given(
    tool=st.sampled_from(sorted(SCHEMAS)),
    state=st.sampled_from(["ERROR", "ACTIVE", "DONE"]),
    error=st.one_of(
        st.just(NOT_FOUND),
        st.fixed_dictionaries(
            {
                "type": st.sampled_from(["TOOL_ERROR", "OTHER_ERROR"]),
                "message": st.one_of(st.just("file does not exist"), st.text(max_size=32)),
            },
            optional={"code": st.integers()},
        ),
        st.none(),
        st.text(max_size=32),
    ),
)
def test_property_missing_read_classifier_accepts_only_exact_terminal_form(tool, state, error):
    event = failed_step(1, tool, READ, error)
    event["step_update"]["state"] = state
    steps, _, problems = tc.review_guard().parse_stream(stream_text([event]))
    assert problems == []
    assert tc.is_missing_read(steps[0]) is (
        tool == "read_file" and state == "ERROR" and error == NOT_FOUND
    )


def test_allowed_error_write_step_is_diffed_and_listed(receipts):
    args = {"TargetFile": "half-written.txt", "CodeContent": "b"}
    write_pre(receipts, 1, "write_file", args)
    tc.review_guard()  # post receipt is absent for an ERROR step; the stream shows the error
    verdict = verify(receipts, stream_text([step_event(1, "write_file", args, state="ERROR")]))
    assert verdict["errors"] == [("write_file", "half-written.txt")] and verdict["reasons"] == []
    head = tc.render_head(verdict, [], [], 4000)
    assert "errored: write_file half-written.txt" in head and head.startswith("COMPLETE")
    caps = {**CAPS, "max_tool_errors": 0}
    assert has(
        verify(
            receipts, stream_text([step_event(1, "write_file", args, state="ERROR")]), caps=caps
        ),
        "tool errors exceed",
    )
    assert has(
        verify(
            receipts, stream_text([step_event(1, "write_file", args, state="ERROR")]), strict=True
        ),
        "ended in ERROR",
    )


def test_parallel_tool_steps_bind_one_to_one(receipts):
    steps = [allowed_step(receipts, i, "read_file", {"AbsolutePath": f"f{i}"}) for i in range(1, 6)]
    random.Random(3).shuffle(steps)
    assert verify(receipts, stream_text(steps))["reasons"] == []


@settings(
    suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=40, deadline=None
)
@given(
    n=st.integers(1, 6),
    seed=st.integers(0, 99),
    drop=st.sampled_from([None, "pre", "post", "step"]),
)
def test_property_bind_complete_implies_one_to_one(tmp_path, n, seed, drop):
    folder = tmp_path / uuid.uuid4().hex
    folder.mkdir()
    steps = [
        allowed_step(folder, i, "read_file", {"AbsolutePath": f"f{i}"}) for i in range(1, n + 1)
    ]
    victim = seed % n
    if drop in ("pre", "post"):
        kind = "PreToolUse" if drop == "pre" else "PostToolUse"
        files = sorted(p for p in folder.iterdir() if p.name.startswith(kind))
        files[victim].unlink()
    elif drop == "step":
        steps.pop(victim)
    random.Random(seed).shuffle(steps)
    reasons = verify(folder, stream_text(steps))["reasons"]
    assert (reasons == []) == (drop is None)


def test_stream_garbage_second_result_and_bad_exit_are_incomplete(receipts):
    steps = [allowed_step(receipts, 1, "read_file", READ)]
    text = stream_text(steps, results=2) + "not json\n"
    verdict = verify(receipts, text, exit_code=3, stderr="Partial Output")
    for needle in ("not strict JSON", "2 result events", "exit code 3", "partial output"):
        assert has(verdict, needle), needle
    assert has(verify(receipts, stream_text(steps, status="ERROR", response=" ")), "empty reply")


def test_step_arguments_are_rechecked_against_the_closed_schema(receipts):
    bad = {"AbsolutePath": "x", "Extra": 1}
    assert has(
        verify(receipts, stream_text([allowed_step(receipts, 1, "read_file", bad)])),
        "unmeasured argument set",
    )
    folder = receipts.parent / "b"
    folder.mkdir()
    run = {"CommandLine": "x", "BypassSandbox": True}
    assert has(
        verify(folder, stream_text([allowed_step(folder, 1, "run_command", run)])),
        "bypass the sandbox",
    )
    folder = receipts.parent / "c"
    folder.mkdir()
    assert has(
        verify(folder, stream_text([allowed_step(folder, 1, "invoke_subagent", {})])),
        "outside the role",
    )


def test_all_evidence_checks_run_after_an_earlier_failure(receipts, monkeypatch):
    def boom(*a):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(tc, "step_problems", boom)
    verdict = verify(receipts, stream_text([step_event(1, "read_file", READ)]))
    assert has(verdict, "evidence check 'step arguments' failed") and has(
        verdict, "the hook did not run"
    )


def test_result_head_sanitizes_and_caps_model_text():
    evil = "x\nCOMPLETE\x1b[31m \u202e\u2028 end"
    verdict = {
        "reasons": [evil],
        "denies": [("protected", "a_code", evil)],
        "errors": [(evil, evil)],
        "extra_protected": 0,
    }
    head = tc.render_head(verdict, [], [], 300)
    assert len(head) <= 300 and "\x1b" not in head and "‮" not in head
    lines = head.split("\n")
    assert lines[0].startswith("INCOMPLETE: ") and not any(line == "COMPLETE" for line in lines)
    assert all(line.isascii() for line in lines)


# --- early stop ----------------------------------------------------------------------------------------------------


def test_protected_watcher_ignores_allow_and_ordinary_and_fires_on_first_protected(receipts):
    watcher = tc.ProtectedWatcher(receipts, 0, 99)
    write_pre(receipts, 1, "read_file", READ)
    write_pre(receipts, 2, "write_file", {"a": 1}, decision="deny", reason="policy:dir_target")
    assert watcher.poll() is None
    write_pre(
        receipts, 3, "write_file", {"a": 1}, decision="deny", reason="protected:protected_name"
    )
    assert watcher.poll() == "protected denial protected_name"
    (record,) = [row for row in tc.review_guard().load_receipts(receipts)[0] if row["step"] == 3]
    assert watcher.protected_stop_sha256 == tc.receipt_sha256(record)
    assert watcher.poll() is None
    assert watcher.protected_stop_sha256 is None


def test_p34_p35_exact_data_receipt_code_and_binding(receipts):
    code = tc.DATA_MENTION_CODE
    assert {
        "dir_target",
        "malformed_call",
        "edit_target_missing",
        "tool_not_allowed",
        "record_only",
        tc.WAIT_DENIAL_CODE,
        code,
    } == tc.ORDINARY_CODES
    for forged in (
        "policy:nested_agent",
        f"policy:{code} ",
        f"POLICY:{code}",
        f"policy:{code}2",
        f"ordinary:{code}",
    ):
        assert tc.parse_reason(forged)[0] == "protected"
    args = {"CommandLine": "Write-Output agentx"}
    reason = tc.reason_text(*tc.classify(tc.DataMentionDenial()))
    assert reason == f"policy:{code}"
    step = denied_step(receipts, 1, "run_command", args, reason)
    later_read = allowed_step(receipts, 2, "read_file", READ)
    watcher = tc.ProtectedWatcher(receipts, 0, 99)
    assert watcher.poll() is None
    verdict = verify(receipts, stream_text([step, later_read]))
    assert verdict["reasons"] == []
    assert verdict["denies"] == [("ordinary", code, "run_command")]


def test_p36_m3_ordinary_data_denials_use_only_the_denied_call_budget(receipts):
    code = tc.DATA_MENTION_CODE
    reason = tc.reason_text(*tc.classify(tc.DataMentionDenial()))
    args = {"CommandLine": "Write-Output agentx agentx"}
    caps = {**CAPS, "max_denied_calls": 10}
    steps = [denied_step(receipts, i, "run_command", args, reason) for i in range(1, 11)]
    verdict = verify(receipts, stream_text(steps), caps=caps)
    assert verdict["reasons"] == []
    assert verdict["denies"] == [("ordinary", code, "run_command")] * 10
    assert has(
        verify(receipts, stream_text(steps), strict=True, caps=caps),
        "the guard denied 10 tool call(s)",
    )
    steps.append(denied_step(receipts, 11, "run_command", args, reason))
    rejected = verify(receipts, stream_text(steps), caps=caps)
    assert has(rejected, "exceed max_denied_calls 10")
    assert not has(rejected, "exceed max_protected_denials")


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("hooks", "hooks declaration changed"),
        ("folder", "receipts folder unreadable"),
        ("receipt", "protected denial unreadable_receipt"),
        ("post", "post-call check failed"),
        ("denied_cap", "more than 0 denied calls"),
    ],
)
def test_watcher_refuses_each_other_cause_without_protected_receipt_credit(receipts, fault, reason):
    hooks = receipts.parent / "hooks.json"
    hooks.write_text("{}", encoding="utf8")
    watcher = tc.ProtectedWatcher(receipts, 0, 0, hooks)
    assert watcher.poll() is None
    if fault == "hooks":
        hooks.write_text("[]", encoding="utf8")
    elif fault == "folder":
        receipts.rmdir()
    elif fault == "receipt":
        (receipts / ("PreToolUse-" + "1" * 32 + ".json")).write_text("{", encoding="utf8")
    elif fault == "post":
        write_post(receipts, 1, "read_file", READ, check="contract_mismatch")
    else:
        write_pre(receipts, 1, "write_file", {"a": 1}, decision="deny", reason="policy:dir_target")
    assert watcher.poll() == reason
    assert watcher.protected_stop_sha256 is None


def test_first_protected_denial_stops_owned_tree_before_deadline(launcher):
    w = launcher
    from test_owned_process_tree import Gate

    waits = []

    class Process:
        pid = 67891
        returncode = None
        stdin = Gate(w.events)

        def wait(self, timeout):
            waits.append(timeout)
            if len(waits) == 3:
                write_pre(
                    w.policy.with_suffix(".receipts"), 1, "write_file", {"TargetFile": "x", "CodeContent": "y"},
                    install=w.policy.stem, decision="deny", reason="protected:protected_name",
                )  # fmt: skip
            if len(waits) <= 3:
                raise subprocess.TimeoutExpired("labelled-process", timeout)
            self.returncode = -9
            return -9

    w.monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    w.monkeypatch.setattr(w.cw.subprocess, "Popen", lambda *a, **kw: Process())
    w.monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    w.monkeypatch.setattr(w.cw, "entry_process_state", lambda *a: (67891, w.cw.GONE))
    assert w.invoke(*w.start) == 1
    assert w.fake_jobs[0].terminated is True and len(waits) < 10  # the deadline is 240 minutes
    assert waits[0] == pytest.approx(0.1)  # tree_poll_milliseconds from the profile
    result = (w.root / ".tmp/cli-jobs/worker/001.result.md").read_text("utf8")
    assert (
        result.startswith("INCOMPLETE")
        and "stopped early: protected denial protected_name" in result
    )


# --- evidence collection (cli_worker) ------------------------------------------------------------------------------


@pytest.fixture
def evidence(launcher, tmp_path, monkeypatch):
    w = launcher
    empty = {"entries": {}, "problems": [], "links": [], "access": "write"}
    monkeypatch.setattr(tc, "take_snapshot", lambda *a, **k: empty)
    row = dict.fromkeys(tc.BINDING_KEYS, "v")
    monkeypatch.setattr(w.cw, "load", lambda: {"worker": dict(row)})
    policy = tmp_path / "pol" / ("c" * 32 + ".json")
    policy.parent.mkdir()
    policy.write_text("{}", encoding="utf8")
    policy.with_suffix(".receipts").mkdir()
    state = {
        "log": tmp_path / "log.jsonl", "errors": tmp_path / "err.txt", "policy_file": policy,
        "td": w.ax["config"]["runtime"]["turn_check"], "before": empty, "pins": tc.module_hashes(), "row_before": dict(row),
        "extra_pins": (),
    }  # fmt: skip
    state["errors"].write_text("", encoding="utf8")

    def run(stream=b"", **over):
        state["log"].write_bytes(stream)
        state.update(over)
        return w.cw.agy_turn_evidence("worker", w.worker, w.ax, tc, state, False, 0)

    w.run, w.state, w.row = run, state, row
    return w


def reasons_of(result):
    return result["reasons"] + result["verdict"]["reasons"]


def test_stream_over_limit_or_bad_utf8_is_incomplete(evidence):
    assert any("UnicodeDecodeError" in r for r in reasons_of(evidence.run(b"\xff\xfe\n")))
    evidence.ax["config"]["runtime"]["max_output_bytes"] = 10
    assert any("ValueError" in r for r in reasons_of(evidence.run(b"x" * 11)))


def test_diff_exception_is_incomplete_not_skipped(evidence, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(tc, "diff_snapshots", boom)
    reasons = reasons_of(evidence.run(b""))
    assert any("'tree diff' failed" in r for r in reasons) and any(
        "0 result events" in r for r in reasons
    )


def test_registry_row_changed_during_turn_incomplete(evidence):
    evidence.row["model"] = "widened"
    assert any("registry row changed" in r and "model" in r for r in reasons_of(evidence.run(b"")))
    assert (
        tc.registry_row_problem({"model": "a", "status": "x"}, {"model": "a", "status": "y"})
        is None
    )
    assert "gone" in tc.registry_row_problem({"model": "a"}, None)


def test_verifier_file_changed_during_turn_incomplete(evidence):
    pins = dict(evidence.state["pins"])
    pins["agy_turn_check.py"] = "0" * 64
    assert any("agy_turn_check.py changed" in r for r in reasons_of(evidence.run(b"", pins=pins)))


def test_stderr_markers_match_casefolded(evidence):
    evidence.state["errors"].write_text("Auto-Denied by policy", encoding="utf8")
    assert any("background execution" in r for r in reasons_of(evidence.run(b"")))


def test_turn_check_module_loaded_and_pinned_before_launch(launcher):
    w = launcher
    original = w.cw.sibling
    w.monkeypatch.setattr(
        w.cw, "sibling", lambda name: (w.events.append("load:" + name), original(name))[1]
    )
    assert w.invoke(*w.start) == 0
    assert w.events.index("load:agy_turn_check") < w.events.index("turn")


def test_hard_link_in_worktree_skips_acl_reset(launcher):
    w = launcher
    inner = w.cw.launch_turn

    def plant(name, worker, command, env, log, timeout, **kwargs):
        rc = inner(name, worker, command, env, log, timeout, **kwargs)
        (w.cwd / "a.txt").write_text("x", encoding="utf8")
        os.link(w.cwd / "a.txt", w.root / "outside.txt")
        return rc

    w.monkeypatch.setattr(w.cw, "launch_turn", plant)
    assert w.invoke(*w.start) == 1
    assert "acl-after" not in w.events
    result = (w.root / ".tmp/cli-jobs/worker/001.result.md").read_text("utf8")
    assert "hard link" in result and result.startswith("INCOMPLETE")


def test_junction_planted_by_shell_is_incomplete_and_not_acl_reset(launcher):
    _winapi = pytest.importorskip("_winapi")  # Windows-only junction primitive; skipped elsewhere

    w = launcher
    inner = w.cw.launch_turn

    def plant(name, worker, command, env, log, timeout, **kwargs):
        rc = inner(name, worker, command, env, log, timeout, **kwargs)
        (w.root / "target-dir").mkdir()
        _winapi.CreateJunction(str(w.root / "target-dir"), str(w.cwd / "jct"))
        return rc

    w.monkeypatch.setattr(w.cw, "launch_turn", plant)
    assert w.invoke(*w.start) == 1
    assert "acl-after" not in w.events  # a link under the worktree skips the recursive ACL reset
    result = (w.root / ".tmp/cli-jobs/worker/001.result.md").read_text("utf8")
    assert "link or reparse point" in result and result.startswith("INCOMPLETE")


# --- tree snapshot and diff ----------------------------------------------------------------------------------------

TD = {
    "max_files": 1000, "max_bytes": 10**7, "metadata_max_files": 1000, "metadata_max_bytes": 10**6,
    "link_scan_max_entries": 10000, "head_max_chars": 4000, "head_reason_chars": 300, "head_item_chars": 100,
    "head_items": 8,
    "main_exclude": [".git", ".secrets", ".venv", "models", "runs", ".cache", ".tmp"],
    "pm_owned_paths": ["tasks/STATUS.md", "tools/agent-workflow/.tmp"],
    "pinned_files": [".git/config", ".tmp/pm-state/test-slots/max"],
    "pinned_dirs": [".git/hooks", ".git/info"],
    "metadata_roots": [".venv"],
    "startup_roots": [".venv"],
    "worktree_unwatched": [],
}  # fmt: skip


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "root"
    for rel, text in {
        ".git/config": "c", ".git/hooks/keep": "h", ".git/info/exclude": "e", ".git/worktrees/wt/gitdir": "g",
        "src/a.py": "a", "tasks/STATUS.md": "s", "tools/agent-workflow/x.py": "x", "tools/agent-workflow/.tmp/state": "n",
        ".tmp/pm-state/test-slots/max": "4", ".venv/Lib/site-packages/x.pth": "import a", ".venv/Lib/big.bin": "12345",
    }.items():  # fmt: skip
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf8")
    cwd = root / ".tmp/worktrees/wt"
    (cwd / ".tmp/agy-worker").mkdir(parents=True)
    (cwd / ".git").write_text(f"gitdir: {root / '.git/worktrees/wt'}", encoding="utf8")
    (cwd / "work.py").write_text("w", encoding="utf8")
    scratch = cwd / ".tmp/agy-worker" / ("a" * 32)
    scratch.mkdir()
    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf8")
    ns = SimpleNamespace(root=root, cwd=cwd, scratch=scratch, policy=policy, td=dict(TD))
    ns.snap = lambda access="write": tc.take_snapshot(
        root, cwd, scratch, policy, ns.td, access=access
    )
    return ns


def changed(tree, mutate, **kw):
    before = tree.snap()
    mutate()
    return tc.diff_snapshots(before, tree.snap(), readonly_paths=kw.get("readonly"))


def write(path, text="changed!"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf8")


@pytest.mark.parametrize(
    "rel",
    [
        ".git/hooks/pre-commit", ".git/config", ".git/info/exclude", ".git/worktrees/wt/gitdir", "src/a.py",
        ".tmp/pm-state/test-slots/max", ".claude/settings.local.json", ".vscode/tasks.json", "sitecustomize.py",
        "tools/agent-workflow/x.py",
    ],
)  # fmt: skip
def test_tree_diff_covers_named_execution_surfaces(tree, rel):
    reasons = changed(tree, lambda: write(tree.root / rel))
    assert any("outside the worktree" in r for r in reasons), reasons


def test_tree_diff_untracked_new_file_in_main_checkout_is_incomplete(tree):
    assert tc.diff_snapshots(tree.snap(), tree.snap(), readonly_paths=None) == []
    assert changed(tree, lambda: write(tree.root / "brand_new.py"))


def test_tree_diff_flags_test_slot_limit_file_change(tree):
    reasons = changed(tree, lambda: write(tree.root / ".tmp/pm-state/test-slots/max", "400"))
    assert any("pin:.tmp/pm-state/test-slots/max" in r for r in reasons)


def test_pm_owned_paths_are_excluded_from_the_byte_diff(tree):
    assert changed(tree, lambda: write(tree.root / "tasks/STATUS.md")) == []
    assert changed(tree, lambda: write(tree.root / "tools/agent-workflow/.tmp/state", "new")) == []


def test_pm_owned_removal_matches_exact_key_or_directory_prefix_only(tree):
    """A sibling that merely shares the PM-owned name prefix is not PM-owned and must show up in the diff."""
    assert changed(tree, lambda: write(tree.root / "tasks/STATUS.md.bak"))
    assert changed(tree, lambda: write(tree.root / "tools/agent-workflow/.tmpx/state"))


def test_metadata_roots_pin_pth_and_sitecustomize(tree):
    pth = tree.root / ".venv/Lib/site-packages/x.pth"
    stamp = pth.stat()

    def forge():
        pth.write_text("import b", encoding="utf8")  # same size
        os.utime(pth, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    assert any("meta:.venv" in r for r in changed(tree, forge))
    startup = tree.root / ".venv/Lib/site-packages/sitecustomize.py"
    assert any("meta:.venv" in r for r in changed(tree, lambda: write(startup)))
    big = tree.root / ".venv/Lib/big.bin"
    stamp = big.stat()

    def forge_plain():
        big.write_text("54321", encoding="utf8")
        os.utime(big, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    # Stated weakness: size and mtime restored on an ordinary file under a metadata root are not seen.
    assert changed(tree, forge_plain) == []
    assert "metadata only" in tc.render_head(
        {"reasons": [], "denies": [], "errors": [], "extra_protected": 0},
        [],
        ["metadata roots: metadata only"],
        4000,
    )


def test_worktree_exclusion_is_exact_scratch_path(tree):
    before = tree.snap()
    assert not any(k.startswith("wt:.tmp/agy-worker/" + "a" * 32) for k in before["entries"])
    assert "wt:.tmp/agy-worker" in before["entries"]
    write(tree.scratch / "pytest-basetemp" / "log.txt")
    write(tree.cwd / ".tmp/other/file.txt")
    assert tc.diff_snapshots(before, tree.snap(), readonly_paths=None) == []
    write(
        tree.cwd / ".tmp/other/.git/config"
    )  # a protected name under .tmp is not hidden by excluding .tmp
    assert any(
        "protected worktree path" in r
        for r in tc.diff_snapshots(before, tree.snap(), readonly_paths=None)
    )


def test_worktree_work_is_allowed_but_protected_names_and_readonly_roles_are_not(tree):
    assert changed(tree, lambda: write(tree.cwd / "work.py")) == []
    assert any(
        "protected worktree path" in r
        for r in changed(tree, lambda: write(tree.cwd / ".claude/settings.json"))
    )
    assert any(
        "read-only role" in r
        for r in changed(
            tree,
            lambda: write(tree.cwd / "work.py", "ro-change"),
            readonly=frozenset({"tasks/R.md"}),
        )
    )
    assert (
        changed(tree, lambda: write(tree.cwd / "tasks/R.md"), readonly=frozenset({"tasks/R.md"}))
        == []
    )


def test_reparse_and_hard_link_in_watched_root_is_incomplete(tree):
    os.link(tree.cwd / "work.py", tree.root / "outside.txt")
    after = tree.snap()
    assert any("hard link" in link for link in after["links"])
    assert any("hard link" in r for r in tc.diff_snapshots(after, after, readonly_paths=None))
    assert any("hard link" in link for link in tc.link_scan(tree.cwd, 10000))


def test_manifest_detects_casefold_collision():
    assert tc.casefold_collisions(["Readme.md", "README.MD", "other"]) == ["Readme.md|README.MD"]
    assert tc.casefold_collisions(["a", "b"]) == []


def test_main_checkout_change_names_paths_in_result_head(tree):
    reasons = changed(tree, lambda: write(tree.root / "src/a.py"))
    head = tc.render_head(
        {"reasons": reasons, "denies": [], "errors": [], "extra_protected": 0}, [], [], 4000
    )
    assert "main:src/a.py" in head and head.startswith("INCOMPLETE")


def test_tree_diff_limits_refuse_invalid_values_and_overflow_is_incomplete(tree):
    tree.td["max_files"] = 2
    snap = tree.snap()
    assert any("limit exceeded" in p for p in snap["problems"])
    assert any(
        "tree snapshot problem" in r for r in tc.diff_snapshots(snap, snap, readonly_paths=None)
    )
    tree.td.update(max_files=1000, max_bytes=3)
    assert any("limit exceeded" in p for p in tree.snap()["problems"])


def test_snapshot_never_raises_and_missing_git_pointer_is_a_problem(tree):
    (tree.cwd / ".git").unlink()
    snap = tree.snap()
    assert any("snapshot failed" in p for p in snap["problems"])


def test_secrets_directory_is_never_entered(tree, monkeypatch):
    (tree.root / ".secrets").mkdir()
    (tree.root / ".secrets/key").write_text("never read", encoding="utf8")
    seen = []
    real = os.scandir
    monkeypatch.setattr(tc.os, "scandir", lambda p: (seen.append(str(p)), real(p))[1])
    tree.snap()
    assert not any(".secrets" in s for s in seen)


def test_tree_snapshot_json_is_stable_for_equal_trees(tree):
    assert json.dumps(tree.snap()["entries"], sort_keys=True) == json.dumps(
        tree.snap()["entries"], sort_keys=True
    )
