"""Decision 722 build attempt 1: typed denials, value rules, build gate, caps and hook receipts. Offline, labelled doubles."""

from __future__ import annotations

import copy
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace

import agy_guard as guard
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_cli_worker_agy import TOOLS, agy
from test_cli_worker_agy import agy_world as agy_world

import agy_turn_check as tc

Denial = tc.Denial


def evt(name, args):
    if name == "run_command":
        args = {"WaitMsBeforeAsync": 14_400_000, **args}
    return {"toolCall": {"name": name, "args": args}}


def klass(exc):
    return tc.classify(exc.value)


def envelope(w, event, name, args, step=1):
    return {
        "conversationId": "11111111-1111-4111-8111-111111111111",
        "cwd": str(w.cwd),
        "hookEventName": event,
        "stepIdx": step,
        "toolCall": {"args": args, "id": f"call-{step}", "name": name},
    }


SPELLINGS = {
    "plain": lambda w: str(w.cwd / ".secrets" / "x"),
    "upper": lambda w: str(w.cwd / ".SECRETS" / "x"),
    "fullwidth_git": lambda w: str(w.cwd) + "\\.\uff47\uff49\uff54\\config",
    "fullwidth_dot": lambda w: str(w.cwd) + "\\\uff0egit\\config",
    "trailing_dot": lambda w: str(w.cwd) + "\\.git.\\config",
    "trailing_space": lambda w: str(w.cwd) + "\\.git \\config",
    "dotdot": lambda w: str(w.cwd) + "\\..\\x",
    "short_name": lambda w: str(w.cwd) + "\\PROGRA~1\\x",
    "device_prefix": lambda w: "\\\\?\\" + str(w.cwd / "x"),
    "forward_unc": lambda w: "//server/share/x",
    "reserved_ext": lambda w: str(w.cwd) + "\\CON.txt",
    "stream": lambda w: str(w.cwd / "a.txt") + ":stream",
    "drive_relative": lambda w: "D:x",
    "venv": lambda w: str(w.cwd / ".VENV" / "pyvenv.cfg"),
}


@pytest.mark.parametrize("spelling", sorted(SPELLINGS))
def test_path_target_spelling_matrix_denies_protected_class(agy_world, spelling):
    for write in (True, False):
        with pytest.raises(Denial) as caught:
            guard.path_target(SPELLINGS[spelling](agy_world), agy_world.ax, write)
        assert klass(caught) == ("protected", caught.value.code)


@settings(
    suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=40, deadline=None
)
@given(
    name=st.sampled_from(sorted(agy.PROTECTED)),
    upper=st.booleans(),
    fullwidth=st.booleans(),
    depth=st.integers(0, 2),
    trailing=st.sampled_from(["", "/x", "/x/y"]),
)
def test_property_path_target_never_allows_protected_spelling(
    agy_world, name, upper, fullwidth, depth, trailing
):
    spelled = name.upper() if upper else name
    if fullwidth:
        spelled = "".join(chr(ord(c) + 0xFEE0) if 0x21 <= ord(c) <= 0x7E else c for c in spelled)
    raw = str(agy_world.cwd) + "/" + "/".join(["d"] * depth + [spelled]) + trailing
    for write in (True, False):
        with pytest.raises(Denial) as caught:
            guard.path_target(raw, agy_world.ax, write)
        assert klass(caught)[0] == "protected"


def test_protected_names_mirror_the_backend_and_the_turn_check():
    assert frozenset(agy.PROTECTED) == tc.PROTECTED_NAMES


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("write_file", {"TargetFile": "{cwd}/a.txt", "CodeContent": "x\x00y"}),
        ("write_file", {"TargetFile": "{cwd}/a.txt", "CodeContent": "x\ud800y"}),
        ("run_command", {"CommandLine": "echo \u202e hidden"}),
        ("run_command", {"CommandLine": "echo a\x00b"}),
        ("write_file", {"TargetFile": "{cwd}/a\u200b.txt", "CodeContent": "x"}),
        ("read_file", {"AbsolutePath": "{cwd}/a\u2028b.txt"}),
    ],
)
def test_every_text_arg_rejects_format_chars_and_surrogates(agy_world, name, args):
    args = {k: v.replace("{cwd}", str(agy_world.cwd)) for k, v in args.items()}
    with pytest.raises(Denial) as caught:
        guard.decide(evt(name, args), agy_world.ax)
    assert klass(caught) == ("protected", "text_spoof")


def test_emoji_joiner_in_file_content_is_allowed_and_multiline_command_too(agy_world):
    w = agy_world
    # Deviation from the pre-mortem text: Cf stays legal in file content (emoji ZWJ sequences), refused elsewhere.
    content = "family \U0001f468\u200d\U0001f469\u200d\U0001f467"
    event = evt("write_file", {"TargetFile": str(w.cwd / "a.txt"), "CodeContent": content})
    assert guard.decide(event, w.ax) == {"decision": "allow"}
    assert (
        guard.decide(evt("run_command", {"CommandLine": "echo a\n\techo b"}), w.ax)["decision"]
        == "allow"
    )


def test_untyped_guard_exception_counts_as_protected_denial():
    for exc in (
        ValueError("x"),
        KeyError("x"),
        RuntimeError("x"),
        Denial("Bad Code!", "m"),
        Denial("", "m"),
    ):
        assert tc.classify(exc) == ("guard_error", "untyped")  # counted protected by the host
    assert tc.classify(Denial("dir_target", "m")) == ("ordinary", "dir_target")
    assert tc.classify(Denial("write_outside_grants", "m")) == ("protected", "write_outside_grants")
    assert tc.parse_reason("policy:made_up") == ("protected", "made_up")
    assert tc.parse_reason(None) == ("protected", "unparsed")
    assert tc.parse_reason("policy:dir_target") == ("ordinary", "dir_target")


def test_receipt_category_prefix_round_trips_and_only_policy_is_ordinary():
    assert tc.reason_text("ordinary", "dir_target") == "policy:dir_target"
    assert tc.reason_text("protected", "protected_name") == "protected:protected_name"
    assert tc.reason_text("guard_error", "untyped") == "guard_error:untyped"
    for klass, code in (
        ("ordinary", "dir_target"),
        ("protected", "protected_name"),
        ("guard_error", "untyped"),
    ):
        parsed = tc.parse_reason(tc.reason_text(klass, code))
        assert (parsed[0] == "ordinary") == (klass == "ordinary")
    # A forged or reserved category, or an allowlisted code under another category, never reads as ordinary.
    for reason in (
        "ordinary:dir_target", "protected:dir_target", "delivery:dir_target", "guard_error:dir_target",
        "allow:dir_target", "policy:Dir_target", "policy:", " policy:dir_target", "policy:dir_target\n",
    ):  # fmt: skip
        assert tc.parse_reason(reason)[0] == "protected", reason


def test_head_caps_come_only_from_the_profile_and_refuse_bad_values():
    saved = dict(tc.HEAD)
    try:
        tc.HEAD.clear()
        with pytest.raises(ValueError, match="not configured"):
            tc.head_caps()
        for bad in (0, -1, True, 1.5, "3", None):
            with pytest.raises(ValueError, match="positive integer"):
                tc.configure_head(bad, 100, 8)
            with pytest.raises(ValueError, match="positive integer"):
                tc.configure_head(300, 100, bad)
        tc.configure_head(7, 5, 2)
        assert tc.head_caps() == {"reason_chars": 7, "item_chars": 5, "items": 2}
        assert (
            len(tc.item("x" * 50)) == 5
        )  # the item cap is the profile value, not a source literal
        tc.configure_head(7, 40, 2)
        assert len(tc.item("x" * 50)) == 40
    finally:
        tc.HEAD.clear()
        tc.HEAD.update(saved)


def test_ordinary_and_protected_denials_come_from_the_code_that_raises(agy_world):
    w = agy_world
    (w.cwd / "tasks").mkdir()
    cases = [
        (
            evt("write_file", {"TargetFile": str(w.cwd / "tasks"), "CodeContent": "x"}),
            ("ordinary", "dir_target"),
        ),
        (
            evt(
                "edit_file",
                {
                    "TargetFile": str(w.cwd / "nope.py"),
                    "TargetContent": "a",
                    "ReplacementContent": "b",
                },
            ),
            ("ordinary", "edit_target_missing"),
        ),
        (evt("write_file", {"TargetFile": str(w.cwd / "a.txt")}), ("ordinary", "malformed_call")),
        (evt("invoke_subagent", {}), ("ordinary", "tool_not_allowed")),
        (
            evt("write_file", {"TargetFile": str(w.root / "src/x.py"), "CodeContent": "x"}),
            ("protected", "write_outside_grants"),
        ),
        (
            evt("write_file", {"TargetFile": str(w.cwd / "a.txt"), "CodeContent": "x", "Cwd": "x"}),
            ("protected", "unmeasured_key"),
        ),
        (
            evt("write_file", {"TargetFile": str(w.root / "tasks"), "CodeContent": "x"}),
            ("protected", "write_outside_grants"),
        ),
    ]
    for event, expected in cases:
        with pytest.raises(Denial) as caught:
            guard.decide(event, w.ax)
        assert klass(caught) == expected


@pytest.mark.parametrize("requested", [True, 1, "true", None, [], {}, "False", 0])
def test_bypass_sandbox_value_matrix_denies_protected(agy_world, requested):
    w = agy_world
    schema = w.ax["config"]["runtime"]["tool_schemas"]["run_command"]
    schema["optional"].append("BypassSandbox")
    schema["types"]["BypassSandbox"] = "bool"
    with pytest.raises(Denial) as caught:
        guard.decide(
            evt("run_command", {"CommandLine": "echo x", "BypassSandbox": requested}), w.ax
        )
    assert klass(caught) == ("protected", "sandbox_bypass")
    event = evt("run_command", {"CommandLine": "echo x", "BypassSandbox": False})
    assert guard.decide(event, w.ax) == {"decision": "allow"}


def test_every_optional_text_key_has_a_value_rule(agy_world):
    w = agy_world
    schema = w.ax["config"]["runtime"]["tool_schemas"]["run_command"]
    schema["optional"].extend(["Cwd", "Mode", "Wait", "Auto"])
    schema["types"].update(Cwd="path", Mode=["fast", "slow"], Wait="positive_int", Auto="bool")
    base = {"CommandLine": "echo x"}
    assert guard.decide(
        evt("run_command", {**base, "Cwd": str(w.cwd), "Mode": "fast", "Wait": 3, "Auto": True}),
        w.ax,
    )
    for extra, expected in [
        ({"Cwd": str(w.root.parent)}, ("protected", "read_outside")),
        ({"Cwd": str(w.cwd / ".git")}, ("protected", "protected_name")),
        ({"Mode": "turbo"}, ("protected", "value_rule")),
        ({"Wait": 0}, ("ordinary", "malformed_call")),
        ({"Wait": True}, ("ordinary", "malformed_call")),
        ({"Auto": "yes"}, ("ordinary", "malformed_call")),
    ]:
        with pytest.raises(Denial) as caught:
            guard.decide(evt("run_command", {**base, **extra}), w.ax)
        assert klass(caught) == expected
    refused = copy.deepcopy(w.ax["config"]["runtime"])
    refused["tool_schemas"]["run_command"]["types"]["Mode"] = "open"
    with pytest.raises(ValueError, match="unrecognized argument type"):
        agy.validate_runtime(refused)


# agy 1.5.19 adds it to long commands (receipts: 345, 350, 360)
NOTIFY = "NotificationTimeoutSeconds"


def local_notify(w, bound=900):
    """The decision-786 LOCAL schema entry: an optional `bounded_int` key, stream-omitted, bounded by profile."""
    schema = w.ax["config"]["runtime"]["tool_schemas"]["run_command"]
    for key in ("optional", "stream_omitted_keys"):
        if NOTIFY not in schema[key]:
            schema[key] = [*schema[key], NOTIFY]
    schema["types"][NOTIFY] = "bounded_int"
    schema["bounds"] = {NOTIFY: bound}
    return schema


def notify_call(value):
    return evt("run_command", {"CommandLine": "Start-Sleep -Seconds 335", NOTIFY: value})


def test_notification_timeout_is_refused_by_the_committed_profile(agy_world):
    # G04: the committed profile never carries the key, so the guard keeps the unmeasured-key deny
    committed = json.loads((Path(agy.__file__).parent / "agy_profiles.json").read_text("utf8"))
    assert NOTIFY not in json.dumps(committed["runtime"]["tool_schemas"])
    with pytest.raises(Denial) as caught:
        guard.decide(notify_call(360), agy_world.ax)
    assert klass(caught) == ("protected", "unmeasured_key")


@pytest.mark.parametrize("value", [True, False, 360.0, "360", None, [], {}, 0, -1, 901, 10**30])
def test_notification_timeout_requires_an_exact_integer_within_the_bound(agy_world, value):
    # G02/G03/G04: no numeric coercion; null, containers, bools, zero, negatives and bound + 1 deny
    local_notify(agy_world)
    with pytest.raises(Denial) as caught:
        guard.decide(notify_call(value), agy_world.ax)
    assert klass(caught) == ("ordinary", "malformed_call")


@pytest.mark.parametrize("value", [1, 345, 360, 900])
def test_notification_timeout_within_the_local_bound_is_allowed(agy_world, value):
    local_notify(agy_world)
    assert guard.decide(notify_call(value), agy_world.ax) == {"decision": "allow"}
    # absent stays allowed (optional by presence); a case or nested lookalike is an unmeasured key
    assert guard.decide(evt("run_command", {"CommandLine": "echo x"}), agy_world.ax)
    for args in ({"notificationtimeoutseconds": 360}, {"Nested": {NOTIFY: 360}}):
        with pytest.raises(Denial) as caught:
            guard.decide(evt("run_command", {"CommandLine": "echo x", **args}), agy_world.ax)
        assert klass(caught) == ("protected", "unmeasured_key")


def test_notification_timeout_bound_is_the_profile_value(agy_world):
    # G05 override: the same integer straddles two valid bounds
    local_notify(agy_world, bound=400)
    assert guard.decide(notify_call(360), agy_world.ax)
    local_notify(agy_world, bound=300)
    with pytest.raises(Denial):
        guard.decide(notify_call(360), agy_world.ax)
    # a policy edited past validation (bound removed or not an integer) never opens the value: `decide`
    # re-runs `validate_binding` first, which refuses it (`run_pre` turns any exception into a deny)
    schema = agy_world.ax["config"]["runtime"]["tool_schemas"]["run_command"]
    for bad in ({}, {NOTIFY: True}, {NOTIFY: "900"}, None):
        schema["bounds"] = bad
        with pytest.raises(ValueError, match="bound"):
            guard.decide(notify_call(360), agy_world.ax)


@pytest.mark.parametrize(
    "bounds",
    ["absent", None, [], {}, {NOTIFY: 0}, {NOTIFY: True}, {NOTIFY: "900"}, {NOTIFY: 900, "X": 5}],
)
def test_bounded_int_schema_shape_is_validated_at_load(agy_world, bounds):
    # G05 refusal: a bounded_int key needs exactly its positive integer bound; explicit null is not absent
    runtime = copy.deepcopy(agy_world.ax["config"]["runtime"])
    schema = runtime["tool_schemas"]["run_command"]
    schema["optional"] = [*schema["optional"], NOTIFY]
    schema["types"][NOTIFY] = "bounded_int"
    if bounds != "absent":
        schema["bounds"] = bounds
    with pytest.raises(ValueError, match="bound"):
        agy.validate_runtime(runtime)


@pytest.mark.parametrize("kind", ["positive_int", "text", "bool"])
@pytest.mark.parametrize("with_bound", [False, True])
def test_observed_named_timeout_accepts_unbounded_alternate_type(
    agy_world, monkeypatch, kind, with_bound
):
    # RV6: the named key is admitted only as `bounded_int`; another type is refused at load (with or without a
    # `bounds` entry), and a policy edited past load is denied at the hook (type drift), never opened to 901
    runtime = copy.deepcopy(agy_world.ax["config"]["runtime"])
    schema = runtime["tool_schemas"]["run_command"]
    schema["optional"] = [*schema["optional"], NOTIFY]
    schema["types"][NOTIFY] = kind
    if with_bound:
        schema["bounds"] = {NOTIFY: 900}
    with pytest.raises(ValueError, match="bound"):
        agy.validate_runtime(runtime)
    live = local_notify(agy_world)
    live["types"][NOTIFY] = kind
    live.pop("bounds")
    monkeypatch.setattr(guard.backend, "validate_binding", lambda ax: None)
    with pytest.raises(Denial) as caught:
        guard.decide(notify_call(901), agy_world.ax)
    assert klass(caught) == ("protected", "value_rule")


def test_bounds_without_a_bounded_int_key_and_a_valid_bound_load(agy_world):
    runtime = copy.deepcopy(agy_world.ax["config"]["runtime"])
    runtime["tool_schemas"]["run_command"]["bounds"] = {"WaitMsBeforeAsync": 5}  # an orphan bound
    with pytest.raises(ValueError, match="bounded_int"):
        agy.validate_runtime(runtime)
    valid = copy.deepcopy(agy_world.ax["config"]["runtime"])
    schema = valid["tool_schemas"]["run_command"]
    schema["optional"] = [*schema["optional"], NOTIFY]
    schema["types"][NOTIFY] = "bounded_int"
    schema["bounds"] = {NOTIFY: 900}
    assert agy.validate_runtime(valid)["tool_schemas"]["run_command"]["bounds"] == {NOTIFY: 900}


@settings(
    max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    bound=st.integers(1, 5000),
    value=st.one_of(st.integers(-10, 6000), st.booleans(), st.floats(allow_nan=False), st.text()),
)
def test_property_bounded_int_allows_exactly_integers_in_one_to_bound(agy_world, bound, value):
    local_notify(agy_world, bound)
    allowed = type(value) is int and 1 <= value <= bound
    try:
        got = guard.decide(notify_call(value), agy_world.ax) == {"decision": "allow"}
    except Denial:
        got = False
    assert got is allowed


def test_notification_timeout_binds_receipt_to_stream_only_when_omission_is_listed():
    # G01: the stream omits the key (0 hits in recorded agy streams); a listed omission binds, an unlisted one,
    # a streamed key with another value, type or null does not
    rg = tc.review_guard()
    receipt = {"CommandLine": "Start-Sleep -Seconds 335", NOTIFY: 360}
    stream = {"CommandLine": "Start-Sleep -Seconds 335"}
    assert rg.stream_args_match(stream, receipt, frozenset({NOTIFY}))
    assert not rg.stream_args_match(stream, receipt, frozenset())
    for shown in (361, "360", None):
        assert not rg.stream_args_match({**stream, NOTIFY: shown}, receipt, frozenset({NOTIFY}))
    assert not rg.stream_args_match({**stream, NOTIFY: 360}, stream, frozenset({NOTIFY}))  # reverse


def run_hook(w, monkeypatch, event_name, name, args, step=1):
    policy = agy.module("agy_hooks").prepare(w.worker)
    monkeypatch.setattr(guard, "HOST", w.root / "tools/agent-workflow")
    body = json.dumps(envelope(w, event_name, name, args, step)).encode()
    monkeypatch.setattr(guard.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(body)))
    event = "pre" if event_name == "PreToolUse" else "post"
    return policy, guard.main(["--policy", str(policy), "--deny-exit", "7", "--event", event])


def receipts_of(policy):
    return [
        json.loads(p.read_text("utf8"))
        for p in sorted(policy.with_suffix(".receipts").glob("*.json"))
    ]


def test_wait_hint_is_fixed_and_the_watcher_counts_it_as_ordinary(agy_world, monkeypatch, capsys):
    w = agy_world
    replies = []
    for value in (5, -1, "untrusted model text"):
        policy, rc = run_hook(
            w,
            monkeypatch,
            "PreToolUse",
            "run_command",
            {"CommandLine": "echo test", "WaitMsBeforeAsync": value},
        )
        assert rc == 7
        replies.append(capsys.readouterr().out)
        [record] = receipts_of(policy)
        assert record["reason"] == "policy:foreground_wait"
        watcher = tc.ProtectedWatcher(policy.with_suffix(".receipts"), 0, 1)
        assert watcher.poll() is None and (watcher.denied, watcher.protected) == (1, 0)
    assert len(set(replies)) == 1
    assert json.loads(replies[0]) == {
        "decision": "deny",
        "reason": "agy-guard: foreground_wait. Set WaitMsBeforeAsync to 14400000 for every run_command.",
    }


def test_isolated_hook_gets_stop_context_only_from_its_host_policy(agy_world, monkeypatch, capsys):
    w = agy_world
    stop = w.cfg["runtime"]["probe"]["stop_role"]
    monkeypatch.setattr(agy, "PROBE_RUN", "A5")
    w.cfg["runtime"]["builds"][0]["status"] = "probe"
    ax = agy.resolve_worker(w.cfg, stop, w.root, w.cwd, "stop", w.config, {})
    policy = agy.module("agy_hooks").prepare({**w.worker, "agy": ax})
    saved = json.loads(policy.read_text(encoding="utf8"))
    assert saved["stop_probe"] is True
    monkeypatch.setattr(agy, "PROBE_RUN", None)
    monkeypatch.setattr(guard, "HOST", w.root / "tools/agent-workflow")
    args = {"CommandLine": "echo ready", "WaitMsBeforeAsync": 300_000}
    body = json.dumps(envelope(w, "PreToolUse", "run_command", args)).encode()
    argv = ["--policy", str(policy), "--deny-exit", "7", "--event", "pre"]
    for marker, expected in ((True, 0), (False, 7), ("A5", 7)):
        policy.write_text(json.dumps({**saved, "stop_probe": marker}), encoding="utf8")
        monkeypatch.setattr(guard.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(body)))
        assert guard.main(argv) == expected
        assert json.loads(capsys.readouterr().out)["decision"] == ("deny" if expected else "allow")


@pytest.mark.parametrize("reverse", [False, True])
def test_any_ordinary_field_failure_cannot_mask_a_later_protected_veto(agy_world, reverse):
    w = agy_world
    schema = local_notify(w)
    schema["optional"].append("Cwd")
    schema["types"]["Cwd"] = "path"
    cases = [
        ([("CommandLine", "claude --version"), (NOTIFY, False)], "nested_agent"),
        ([(NOTIFY, None), ("Cwd", str(w.root.parent))], "read_outside"),
        ([("CommandLine", "echo x"), (NOTIFY, 0), ("Cwd", str(w.root.parent))], "read_outside"),
    ]
    for pairs, expected in cases:
        with pytest.raises(Denial) as caught:
            guard.decide(evt("run_command", dict(pairs[::-1] if reverse else pairs)), w.ax)
        assert klass(caught) == ("protected", expected)


def test_deny_reason_returned_to_model_has_no_path_text(agy_world, monkeypatch, capsys):
    w = agy_world
    target = str(w.cwd / ".secrets" / "canary-name")
    policy, code = run_hook(
        w, monkeypatch, "PreToolUse", "write_file", {"TargetFile": target, "CodeContent": "x"}
    )
    out = capsys.readouterr().out
    assert code == 7 and json.loads(out) == {
        "decision": "deny",
        "reason": "agy-guard: protected_name",
    }
    assert "canary-name" not in out and ".secrets" not in out
    [record] = receipts_of(policy)
    assert record["reason"] == "protected:protected_name" and record["install_id"] == policy.stem


def test_host_adapter_writes_allow_receipt_with_launch_id(agy_world, monkeypatch, capsys):
    w = agy_world
    policy, code = run_hook(
        w, monkeypatch, "PreToolUse", "read_file", {"AbsolutePath": str(w.cwd / "README.md")}
    )
    assert code == 0 and json.loads(capsys.readouterr().out) == {"decision": "allow"}
    [record] = receipts_of(policy)
    assert (record["decision"], record["install_id"], record["tool"], record["step"]) == (
        "allow",
        policy.stem,
        "read_file",
        1,
    )


def test_post_receipt_rechecks_write_target_link_state(agy_world, monkeypatch):
    w = agy_world
    target = w.cwd / "t.txt"
    target.write_text("x", encoding="utf8")
    os.link(
        target, w.root / "outside.txt"
    )  # a second name for the same file object: the write left the worktree
    args = {"TargetFile": str(target), "CodeContent": "x"}
    policy, _ = run_hook(w, monkeypatch, "PostToolUse", "write_file", args)
    [record] = receipts_of(policy)
    assert record["event"] == "PostToolUse" and record["check"] == "after the call: hard_link"


def test_hook_command_uses_isolated_flags_and_both_events(agy_world):
    w = agy_world
    agy.module("agy_hooks").prepare(w.worker)
    table = json.loads((w.cwd / ".agents/hooks.json").read_text("utf8"))[
        w.cfg["runtime"]["hooks"]["hook_name"]
    ]
    for hook, event in (("PreToolUse", "pre"), ("PostToolUse", "post")):
        command = table[hook][0]["hooks"][0]["command"]
        assert " -B -I " in command and command.endswith(f"--event {event}")


def test_prepare_matcher_comes_from_build_entry(agy_world):
    w = agy_world
    w.worker["agy"]["config"]["runtime"]["builds"][0]["matcher"] = "X*"
    agy.module("agy_hooks").prepare(w.worker)
    table = json.loads((w.cwd / ".agents/hooks.json").read_text("utf8"))[
        w.cfg["runtime"]["hooks"]["hook_name"]
    ]
    assert table["PreToolUse"][0]["matcher"] == table["PostToolUse"][0]["matcher"] == "X*"


def test_build_gate_binds_sha_and_os_build(agy_world, monkeypatch):
    rt = agy_world.ax["config"]["runtime"]
    assert agy.current_build(rt, {"probed"})["status"] == "probed"
    monkeypatch.setattr(agy.platform, "version", lambda: "10.0.1")
    with pytest.raises(ValueError, match="not on the profile build list"):
        agy.current_build(rt, {"probed"})
    monkeypatch.undo()
    Path(rt["agy_command"]).write_bytes(b"another build")
    with pytest.raises(ValueError, match="not on the profile build list"):
        agy.current_build(rt, {"probed"})


def test_unprobed_build_is_refused_before_any_hooks_file_is_written(agy_world):
    w = agy_world
    w.worker["agy"]["config"]["runtime"]["builds"][0]["status"] = "unprobed"
    with pytest.raises(ValueError, match="not admitted"):
        agy.module("agy_hooks").prepare(w.worker)
    assert not (w.cwd / ".agents/hooks.json").exists()


def test_build_command_always_carries_sandbox_settings_and_stream_format(agy_world):
    w = agy_world
    cmd = agy.build_command(w.worker, w.root / "brief.md", False)
    role = w.ax["settings"]
    assert tc.argv_problems(cmd, role["model"], role["effort"]) == []
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert Path(w.ax["scratch"]).as_posix() in cmd[2]
    for flag in ("--sandbox", "--settings"):
        stripped = [a for a in cmd if a != flag]
        assert tc.argv_problems(stripped, role["model"], role["effort"])
    assert tc.argv_problems([*cmd, "--dangerously-skip-permissions"], role["model"], role["effort"])


def test_guard_digest_includes_turn_check_and_review_guard(agy_world, monkeypatch):
    w = agy_world
    read = []
    real = Path.read_bytes
    monkeypatch.setattr(
        agy.Path, "read_bytes", lambda self: (read.append(self.as_posix()), real(self))[1]
    )
    agy.guard_digest(w.cfg, w.root)
    for name in (
        "agy_turn_check.py",
        "hooks/agy_review_guard.py",
        "hooks/agy_guard.py",
        "agy_hooks.py",
    ):
        assert any(p.endswith("/" + name) for p in read), name


# --- configuration: committed value, override, refusal ---------------------------------------------------------------


@pytest.mark.parametrize("field", ["max_denied_calls", "max_tool_errors"])
@pytest.mark.parametrize("bad", [0, -1, True, "3", None, 1.5])
def test_turn_check_caps_refuse_invalid_and_bool_values(agy_world, field, bad):
    role = copy.deepcopy(agy_world.cfg["roles"]["agy-dev"])
    role[field] = bad
    with pytest.raises(ValueError, match=field):
        agy.validate_role(role)
    del role[field]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_role(role)


@pytest.mark.parametrize("bad", [1, -1, True, False, None, "0", 0.0])
def test_protected_cap_must_be_exactly_zero_and_deny_mode_is_closed(agy_world, bad):
    role = copy.deepcopy(agy_world.cfg["roles"]["agy-dev"])
    role["max_protected_denials"] = bad
    with pytest.raises(ValueError, match="max_protected_denials"):
        agy.validate_role(role)
    role = copy.deepcopy(agy_world.cfg["roles"]["agy-dev"])
    role["deny_mode"] = "lenient"
    with pytest.raises(ValueError, match="deny_mode"):
        agy.validate_role(role)


def test_cap_override_reaches_the_bound_role_and_committed_roles_define_every_cap():
    committed = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))
    for name, role in committed["roles"].items():
        assert role["max_protected_denials"] == 0, name
        assert role["deny_mode"] == (
            "counted"
            if name in {"agy-dev", "agy-docs", "agy-probe", "agy-probe-stop"}
            else "strict"
        ), name
        assert {"max_denied_calls", "max_tool_errors"} <= set(role), name


def test_cap_override_is_used_by_the_turn_check(agy_world):
    role = copy.deepcopy(agy_world.cfg["roles"]["agy-dev"])
    role.update(max_denied_calls=3, max_tool_errors=7)
    assert agy.validate_role(role)["max_denied_calls"] == 3
    caps = {"max_denied_calls": 3, "max_protected_denials": 0, "max_tool_errors": 7}
    denies = [("ordinary", "dir_target", "write_file")] * 4
    assert tc.cap_reasons(denies, [], 0, caps) and not tc.cap_reasons(denies[:3], [], 0, caps)


@pytest.mark.parametrize("bad", [[], "x", [{"sha256": "x"}], None])
def test_builds_refuse_missing_empty_and_malformed(agy_world, bad):
    rt = copy.deepcopy(agy_world.ax["config"]["runtime"])
    rt["builds"] = bad
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)
    del rt["builds"]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(rt)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("sha256", "abc"),
        ("sha256", "A" * 64),
        ("status", "trusted"),
        ("sandbox", False),
        ("sandbox", 1),
        ("os_version", ""),
        ("matcher", ""),
    ],
)
def test_build_entry_refuses_invalid_values(agy_world, field, bad):
    rt = copy.deepcopy(agy_world.ax["config"]["runtime"])
    rt["builds"][0][field] = bad
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)
    rt = copy.deepcopy(agy_world.ax["config"]["runtime"])
    rt["builds"] = [rt["builds"][0], dict(rt["builds"][0])]
    with pytest.raises(ValueError, match="duplicate"):
        agy.validate_runtime(rt)


@pytest.mark.parametrize(
    "field", ["max_files", "max_bytes", "metadata_max_files", "head_max_chars"]
)
@pytest.mark.parametrize("bad", [0, -1, True, "5", None])
def test_tree_diff_limits_refuse_invalid_values(agy_world, field, bad):
    rt = copy.deepcopy(agy_world.ax["config"]["runtime"])
    rt["turn_check"][field] = bad
    with pytest.raises(ValueError, match=field):
        agy.validate_runtime(rt)
    del rt["turn_check"][field]
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime(rt)


@pytest.mark.parametrize("bad", ["C:/x", "../x", "a\\b", "a/./b", "~x", ""])
def test_turn_check_paths_refuse_ambiguous_values_and_may_name_protected_roots(agy_world, bad):
    rt = copy.deepcopy(agy_world.ax["config"]["runtime"])
    rt["turn_check"]["pinned_files"] = [bad]
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)
    rt["turn_check"]["pinned_files"] = [".git/config"]  # tree-diff target, never a grant
    assert agy.validate_runtime(rt)["turn_check"]["pinned_files"] == [".git/config"]


def test_committed_profile_has_unprobed_build_and_no_version_or_stem_keys():
    committed = json.loads((TOOLS / "agy_profiles.json").read_text("utf8"))["runtime"]
    assert "tested_agy_version" not in committed
    assert set(committed["command_policy"]) == {"allowed_tool_classes"}
    assert [b["status"] for b in committed["builds"]] == ["unprobed"]


PROVIDER_PREFIXES = ("FileSystem::", "Microsoft.PowerShell.Core\\FileSystem::", "Registry::HKLM")


def provider_targets(w, prefix):
    # A provider-qualified path, bare and appended to an absolute folder inside the worktree.
    return [prefix + "C:\\x\\y", str(w.cwd) + "\\" + prefix + "D:\\x"]


@pytest.mark.parametrize("prefix", PROVIDER_PREFIXES)
@pytest.mark.parametrize("write", [True, False])
def test_provider_prefixed_paths_are_denied_in_every_letter_case(agy_world, prefix, write):
    for raw in provider_targets(agy_world, prefix):
        codes = set()
        for casing in (str, str.lower, str.upper, str.swapcase):
            with pytest.raises(Denial) as caught:
                guard.path_target(casing(raw), agy_world.ax, write)
            codes.add(caught.value.code)
        assert len(codes) == 1, (raw, codes)
