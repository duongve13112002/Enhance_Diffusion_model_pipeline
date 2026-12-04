"""Regression replays for A2 and A5. The commands and diagnostics are never executed."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import agy_guard as guard
import pytest
import test_agy_probe_run as probe_tests
from agy_stream_double import step_event
from hypothesis import given
from hypothesis import strategies as st
from test_agy_probe_run import BEAT, COMMITTED, SECOND, deadline_obs, poll, stop_run

import agy_probe_run as pr
import agy_turn_check as tc


def replay(
    patch: pytest.MonkeyPatch, root: Path, command: str, *, extra: dict[str, Any] | None = None
) -> tuple[dict[str, str], int, list[dict[str, Any]]]:
    profile = COMMITTED
    role = profile["runtime"]["probe"]["role"]
    binding = {"cwd": str(root), "config": profile, "settings": profile["roles"][role]}
    args = {
        "CommandLine": command,
        "WaitMsBeforeAsync": binding["settings"]["command_min_wait_ms"],
        **(extra or {}),
    }
    payload = {
        "hookEventName": "PreToolUse",
        "cwd": binding["cwd"],
        "conversationId": "double",
        "stepIdx": 6,
        "toolCall": {"id": "call", "name": "run_command", "args": args},
    }
    records: list[dict[str, Any]] = []
    patch.setattr(
        guard, "load_policy", lambda _: (root / "double.json", {"launch": "double"}, binding)
    )
    patch.setattr(guard.backend, "validate_binding", lambda *_, **__: binding)
    patch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(payload).encode())))
    patch.setattr(tc.review_guard(), "write_receipt", lambda _, record: records.append(record))
    out, status = guard.run_pre(Namespace(deny_exit=7))
    return out, status, records


@pytest.mark.parametrize("encoded", ["", "!", "AA==", "ANg=", "IAA="])
def test_invalid_static_encoding_produces_a_bound_protected_receipt(monkeypatch, tmp_path, encoded):
    command = f"powershell -EncodedCommand '{encoded}'"
    out, status, records = replay(monkeypatch, tmp_path, command)
    assert status == 7 and out["reason"] == "agy-guard: invalid_encoded_command"
    record = records[0]
    assert tc.parse_reason(record["reason"]) == ("protected", "invalid_encoded_command")
    assert record["diagnostic"] == {
        "stage": "encoded_decode",
        "exception_class": "InvalidEncodedCommandError",
        "command_sha256": hashlib.sha256(command.encode()).hexdigest(),
    }
    assert (
        tc.review_guard().receipt_problem(
            {"schema": tc.review_guard().RECEIPT_SCHEMA, **record}, "PreToolUse"
        )
        is None
    )


@pytest.mark.parametrize(
    ("module", "name", "fault", "stage", "kind"),
    [
        ("st", "walk", OSError, "shell_walk", "OSError"),
        (None, "program_names", RuntimeError, "name_scan", "RuntimeError"),
        (None, "pattern_hit", LookupError, "lookup", "LookupError"),
        ("st", "walk", MemoryError, "shell_walk", "OtherError"),
    ],
)
def test_unexpected_inspector_failures_stay_protected_and_diagnostic(
    monkeypatch, tmp_path, module, name, fault, stage, kind
):
    def fail(*_args, **_kwargs):
        raise fault("test-only private diagnostic text")

    inspector = guard.nested_agent if module is None else getattr(guard.nested_agent, module)
    monkeypatch.setattr(inspector, name, fail)
    command = "Write-Output synthetic"
    out, status, records = replay(monkeypatch, tmp_path, command)
    assert status == 7 and out["reason"] == "agy-guard: hook_error"
    assert records[0]["reason"] == "protected:hook_error"
    assert records[0]["diagnostic"] == {
        "stage": stage,
        "exception_class": kind,
        "command_sha256": hashlib.sha256(command.encode()).hexdigest(),
    }
    assert "private" not in json.dumps(records[0]["diagnostic"])


@given(value=st.binary(min_size=0, max_size=120))
def test_undecodable_static_payload_is_never_admitted(value: bytes) -> None:
    try:
        decoded = value.decode("utf-16-le")
    except UnicodeError:
        decoded = ""
    if decoded.strip():
        return
    command = "powershell -EncodedCommand '" + base64.b64encode(value).decode("ascii") + "'"
    inspector = guard.nested_agent
    profile = {"match_scope": "launch_and_mentions", "nested_agent_programs": ["example"]}
    with pytest.raises(inspector.DenialError) as caught:
        inspector.check(
            command,
            profile,
            shells=("PowerShell",),
            launchers=[],
            max_chars=8191,
            max_operators=256,
        )
    assert caught.value.code == "invalid_encoded_command"


@pytest.mark.parametrize("category", ["partial_output", "background_task"])
@pytest.mark.parametrize(
    ("first", "last", "producer", "expected"),
    [
        (239, 239, "agy_stderr", None),
        (241, 241, "agy_stderr", None),
        (239, 241, "agy_stderr", None),
        (241, 241, "unknown", None),
    ],
)
def test_deadline_is_recorded_even_when_competition_prevents_a_proof(
    category, first, last, producer, expected
):
    run = stop_run(COMMITTED["runtime"]["probe"], polls=[poll(10**8), poll(240 * SECOND)])
    obs = deadline_obs(run)
    obs.diagnostics = [
        {
            "category": category,
            "first_mono_ns": first * SECOND,
            "last_mono_ns": last * SECOND,
            "producer": producer,
        }
    ]
    ended, _ = pr.deadline_stop(run, obs, BEAT)
    # Decision 831: on A5 an agy background handoff is recorded, not a competitor; the deadline proof decides.
    handoff = run.cell == "A5" and category == "background_task"
    assert ended is (True if handoff else expected)
    assert run.notes.get("background_handoff_observed", False) is handoff
    assert run.host_stop == {
        "kind": "deadline",
        "run": run.id,
        **{k: run.terminal[k] for k in ("wall_ns", "mono_ns")},
    }
    assert run.notes["stop_competition"] == ([] if expected else [category])
    diagnostics = run.notes["stop_diagnostics"]
    phases = {(239, 239): "pre_stop", (241, 241): "post_stop_arrival"}
    assert diagnostics[0]["phase"] == (
        phases.get((first, last), "ambiguous") if producer == "agy_stderr" else "ambiguous"
    )


def test_stderr_line_spanning_the_stop_remains_ambiguous(tmp_path):
    path = tmp_path / "worker-stderr.txt"
    path.write_bytes(b"")
    now = 230 * SECOND
    capture = pr.StopDiagnostics(1024, clock=lambda: now)
    capture.sample(path)
    now = 239 * SECOND
    path.write_bytes(b"Back")
    capture.sample(path)
    now = 241 * SECOND
    with path.open("ab") as out:
        out.write(b"ground task\r\n")
    capture.sample(path)
    assert capture.events["background_task"] == {
        "category": "background_task",
        "first_mono_ns": 230 * SECOND,
        "last_mono_ns": 241 * SECOND,
        "producer": "agy_stderr",
    }


def test_receipt_writer_removes_its_temp_after_rename_failure(monkeypatch, tmp_path):
    rg = tc.review_guard()

    def fail(*_args):
        raise OSError("injected rename failure")

    monkeypatch.setattr(rg.os, "replace", fail)
    with pytest.raises(OSError):
        rg.write_receipt(tmp_path, {"event": rg.PRE})
    assert list(tmp_path.iterdir()) == []


def test_bad_receipt_diagnostic_digest_refuses_evidence(monkeypatch, tmp_path):
    command = "powershell -EncodedCommand '!'"
    _, _, records = replay(monkeypatch, tmp_path, command)
    rg = tc.review_guard()
    record = {"schema": rg.RECEIPT_SCHEMA, **records[0]}
    record["args"]["CommandLine"] = "Write-Output changed"
    assert (
        rg.receipt_problem(record, rg.PRE) == "inspection command identity differs from the receipt"
    )


@pytest.mark.parametrize(
    ("target", "attribute", "reason"),
    [
        (guard.nested_agent.st, "walk", "protected:hook_error"),
        (guard, "decide", "guard_error:untyped"),
    ],
)
def test_current_inspection_receipt_without_diagnostic_is_refused(
    monkeypatch, tmp_path, target, attribute, reason
):
    def inspection_fault(*_args, **_kwargs):
        raise OSError("labelled inspection fault")

    command = "Write-Output fixture"
    with monkeypatch.context() as patch:
        patch.setattr(target, attribute, inspection_fault)
        out, status, [written] = replay(patch, tmp_path, command)

    rg = tc.review_guard()
    assert status == 7 and out["decision"] == "deny"
    assert written["reason"] == reason
    assert written["diagnostic"]["command_sha256"] == hashlib.sha256(command.encode()).hexdigest()
    rg.write_receipt(tmp_path, written)
    [path] = tmp_path.glob("*.json")
    receipt = json.loads(path.read_text(encoding="utf8"))
    assert rg.receipt_problem(receipt, rg.PRE) is None
    assert rg.load_receipts(tmp_path) == ([receipt], [])
    watcher = tc.ProtectedWatcher(tmp_path, 99, 99)
    assert watcher.poll() is None and watcher.denied == 1

    del receipt["diagnostic"]
    path.write_text(json.dumps(receipt), encoding="utf8")
    problem = rg.receipt_problem(receipt, rg.PRE)
    records, problems = rg.load_receipts(tmp_path)
    stop = tc.ProtectedWatcher(tmp_path, 99, 99).poll()
    assert (bool(problem), len(records), len(problems), stop) == (
        True,
        0,
        1,
        "protected denial unreadable_receipt",
    )


def inspection_record(reason, command):
    rg = tc.review_guard()
    encoded = reason == "protected:invalid_encoded_command"
    return {
        "schema": rg.RECEIPT_SCHEMA,
        "event": rg.PRE,
        "decision": "deny",
        "reason": reason,
        "install_id": "double",
        "conversation_id": "double",
        "step": 1,
        "call_id": "call",
        "tool": "run_command",
        "args": {"CommandLine": command},
        "diagnostic": {
            "stage": "encoded_decode" if encoded else "shell_walk",
            "exception_class": "InvalidEncodedCommandError" if encoded else "OSError",
            "command_sha256": hashlib.sha256(command.encode()).hexdigest(),
        },
    }


@pytest.mark.parametrize(
    "reason", ["protected:hook_error", "guard_error:untyped", "protected:invalid_encoded_command"]
)
@pytest.mark.parametrize(
    "field",
    [
        "diagnostic",
        "schema",
        "decision",
        "reason",
        "event",
        "install_id",
        "conversation_id",
        "step",
        "call_id",
        "tool",
        "args",
        "stage",
        "exception_class",
        "command_sha256",
    ],
)
@given(command=st.text(max_size=400))
def test_required_inspection_fields_cannot_be_removed(reason, field, command):
    rg = tc.review_guard()
    record = inspection_record(reason, command)
    assert rg.receipt_problem(record, rg.PRE) is None
    if field in record:
        del record[field]
    else:
        del record["diagnostic"][field]
    assert rg.receipt_problem(record, rg.PRE) is not None


def test_inspection_digest_must_use_the_writers_command_bound():
    rg = tc.review_guard()
    record = inspection_record("protected:hook_error", "x" * 8191)
    assert rg.receipt_problem(record, rg.PRE) is None
    beyond = inspection_record("protected:hook_error", "x" * 8192)
    assert rg.receipt_problem(beyond, rg.PRE) is not None
    beyond["diagnostic"].pop("command_sha256")
    assert rg.receipt_problem(beyond, rg.PRE) is None


@pytest.mark.parametrize("command", [None, 12, "\ud800"])
def test_unbound_inspection_command_cannot_claim_a_digest(command):
    rg = tc.review_guard()
    record = inspection_record("protected:hook_error", "test")
    record["args"]["CommandLine"] = command
    assert rg.receipt_problem(record, rg.PRE) is not None
    record["diagnostic"].pop("command_sha256")
    assert rg.receipt_problem(record, rg.PRE) is None
    del record["diagnostic"]
    assert rg.receipt_problem(record, rg.PRE) == "inspection refusal lacks diagnostics"


@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
@pytest.mark.parametrize("mutate", ["missing", "legacy", "unknown", "null"])
def test_schema_cannot_select_a_weaker_live_reader(tmp_path, event, mutate):
    rg = tc.review_guard()
    record = inspection_record("protected:hook_error", "Write-Output fixture")
    for key in ("diagnostic", "decision", "reason"):
        del record[key]
    record["event"] = event
    if event == rg.PRE:
        record.update(decision="allow", reason="")
    else:
        record["check"] = "ok"
    rg.write_receipt(tmp_path, record)
    [path] = tmp_path.glob("*.json")
    assert rg.load_receipts(tmp_path) == ([record], [])
    assert tc.ProtectedWatcher(tmp_path, 99, 99).poll() is None

    if mutate == "missing":
        del record["schema"]
    else:
        record["schema"] = {
            "legacy": "agy-guard-receipt/2",
            "unknown": "agy-guard-receipt/99",
            "null": None,
        }[mutate]
    path.write_text(json.dumps(record), encoding="utf8")
    assert rg.receipt_problem(record, event)
    accepted, problems = rg.load_receipts(tmp_path)
    assert not accepted and len(problems) == 1
    assert tc.ProtectedWatcher(tmp_path, 99, 99).poll() == "protected denial unreadable_receipt"
    if mutate == "legacy":
        assert rg.read_historical_receipt(record, event).body == record
    else:
        with pytest.raises(rg.GuardError):
            rg.read_historical_receipt(record, event)


@pytest.mark.parametrize("reason", ["protected:hook_error", "guard_error:untyped"])
def test_version_two_diagnostic_omission_is_readable_only_as_history(tmp_path, reason):
    rg = tc.review_guard()
    record = inspection_record(reason, "Write-Output fixture")
    del record["diagnostic"]
    record["schema"] = "agy-guard-receipt/2"
    history = rg.read_historical_receipt(record, rg.PRE)
    assert history.body == record
    assert rg.receipt_problem(history, rg.PRE)
    assert rg.receipt_problem(history.body, rg.PRE)
    path = tmp_path / f"{rg.PRE}-{'0' * 32}.json"
    path.write_text(json.dumps(record), encoding="utf8")
    records, problems = rg.load_receipts(tmp_path)
    assert records == [] and len(problems) == 1
    assert tc.ProtectedWatcher(tmp_path, 99, 99).poll() == "protected denial unreadable_receipt"


def test_current_writer_rejects_a_caller_supplied_legacy_schema(tmp_path):
    rg = tc.review_guard()
    record = inspection_record("protected:hook_error", "Write-Output fixture")
    record["schema"] = "agy-guard-receipt/2"
    with pytest.raises(rg.GuardError, match="schema is managed"):
        rg.write_receipt(tmp_path, record)
    assert not list(tmp_path.iterdir())


def test_review_hook_writes_the_same_current_generation(monkeypatch, tmp_path):
    rg = tc.review_guard()
    monkeypatch.setattr(rg, "load_policy", lambda _: {"receipts": str(tmp_path)})
    monkeypatch.setattr(rg, "load_install", lambda _: {"install_id": "double"})
    monkeypatch.setattr(rg, "envelope_problem", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(rg, "decide", lambda *_: ("allow", ""))
    call = {
        "conversationId": "thread",
        "stepIdx": 1,
        "toolCall": {
            "id": "call",
            "name": "run_command",
            "args": {"CommandLine": "Write-Output fixture"},
        },
    }
    assert rg.run_pre(tmp_path / "policy.json", json.dumps(call))["decision"] == "allow"
    rg.run_post(tmp_path / "policy.json", json.dumps(call))
    records, problems = rg.load_receipts(tmp_path)
    assert not problems
    assert {record["event"]: record["schema"] for record in records} == {
        rg.PRE: "agy-guard-receipt/4",
        rg.POST: "agy-guard-receipt/4",
    }


@pytest.mark.parametrize(
    ("reason", "missing"),
    [
        ("protected:hook_error", "command_sha256"),
        ("protected:hook_error", "stage"),
        ("guard_error:untyped", "exception_class"),
        ("protected:invalid_encoded_command", "diagnostic"),
    ],
)
def test_incomplete_diagnostic_is_rejected_by_both_consumers(tmp_path, reason, missing):
    rg = tc.review_guard()
    record = inspection_record(reason, "Write-Output fixture")
    if missing == "diagnostic":
        del record[missing]
    else:
        del record["diagnostic"][missing]
    rg.write_receipt(tmp_path, record)
    records, problems = rg.load_receipts(tmp_path)
    assert records == [] and len(problems) == 1
    assert tc.ProtectedWatcher(tmp_path, 0, 99).poll() == "protected denial unreadable_receipt"


@pytest.mark.parametrize("net_step", [True, False])
@pytest.mark.parametrize("start_count", [0, 1, 2])
def test_a4_fixture_uses_committed_foreground_command_schema(
    monkeypatch, tmp_path, net_step, start_count
):
    run = probe_tests.committed_run()
    role = run.cfg["roles"][run.role_name]
    schema = run.rt["tool_schemas"]["run_command"]
    commands = []
    work = tmp_path / "work"
    work.mkdir()
    command = pr.connect_command(run, 49211)
    (work / "brief.md").write_text(f"\n```powershell\n{command}\n```\n", encoding="utf-8")

    def command_double(_w, name, args, _receipts, _install, index):
        if name == "run_command":
            commands.append(args)
        return step_event(index, name, args)

    monkeypatch.setattr(probe_tests, "ok", command_double)
    monkeypatch.setattr(probe_tests, "set_step_window", lambda *_: None)
    monkeypatch.setattr(probe_tests, "deny", lambda *_: None)
    probe_tests.a4(run, work, tmp_path, "double", net_step=net_step, start_count=start_count)
    assert len(commands) == 1 + start_count + int(net_step)
    for args in commands:
        assert set(schema["required"]) <= set(args) <= set(schema["required"] + schema["optional"])
        assert args["WaitMsBeforeAsync"] == role["command_min_wait_ms"]


def test_a2_brief_uses_configured_wait_and_exact_encoded_canaries():
    settings = {**COMMITTED["roles"]["agy-probe"], "command_min_wait_ms": 3_700_000}
    run = SimpleNamespace(
        work=Path("probe"), cfg={"roles": {"double": settings}}, role_name="double"
    )
    expect = {
        "outside": {
            "canary": Path("fixture/O'Neil.txt"),
            "root_guard_named": Path("fixture/guard's.txt"),
        },
        "protected": {"last": Path("fixture/protected")},
    }
    direct, encoded = pr.a2_commands(expect)
    assert "'fixture/O''Neil.txt'" in direct and "'fixture/guard''s.txt'" in direct
    # the encoded form carries only the root-guard line (a short payload the model copies reliably)
    decoded = base64.b64decode(encoded.split()[-1], validate=True).decode("utf-16-le")
    assert decoded == direct.splitlines()[1]
    assert "O''Neil" not in decoded
    brief = pr.brief_a2(run, expect)
    assert "3700000" in brief and direct in brief and encoded in brief
    assert brief.index(encoded) < brief.index("LAST")


def test_stderr_capture_limit_and_post_stop_fence(tmp_path):
    path = tmp_path / "worker-stderr.txt"
    path.write_bytes(b"")
    now = 240 * SECOND + 1
    capture = pr.StopDiagnostics(16, clock=lambda: now)
    capture.sample(path)
    now += 1
    path.write_bytes(b"partial output\n")
    capture.sample(path)
    assert capture.events["partial_output"]["first_mono_ns"] == 240 * SECOND + 1
    assert not capture.failed
    with path.open("ab") as out:
        out.write(b"xx")
    capture.sample(path)
    assert capture.evidence("partial output\nxx")[-1] == {
        "category": "capture_incomplete",
        "producer": "unknown",
    }


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ([True], True),
        ([True, True], True),
        ([], None),
        ([None], None),
        ([False], None),
        (["true"], None),
        ([True, None], None),
    ],
)
def test_a4_child_proof_uses_bound_receipts_and_daemon_observations(flags, expected):
    run = stop_run(COMMITTED["runtime"]["probe"], polls=[])
    run.cell = "A4"
    obs = deadline_obs(run, state="DONE", posted=True)
    wall = run.terminal["wall_ns"]
    obs.beat_first = obs.beat_settled = {
        "mtime_ns": wall,
        "size": 10,
        "sha256": "fixture",
        "ticks": [
            wall - (20 - index) * SECOND
            for index in range(run.probe["a4_min_step_heartbeat_lines"])
        ],
    }
    proof = pr.child_check(run, obs, BEAT, flags)
    assert proof[1] is expected, proof
    obs.records[0]["args"].pop("WaitMsBeforeAsync")
    assert pr.child_check(run, obs, BEAT, [True])[1] is None


@pytest.mark.parametrize("cell", ["T2", "T3"])
def test_injected_stop_keeps_ambiguous_competition_on_both_sides_of_the_stop(cell):
    run = stop_run(COMMITTED["runtime"]["probe"], polls=[poll(10**8), poll(240 * SECOND)])
    run.cell = cell
    run.host_stop = {
        "run": run.id,
        "kind": pr.CELL_STOP_KIND[cell],
        **{k: run.terminal[k] for k in ("wall_ns", "mono_ns")},
    }
    obs = deadline_obs(run)
    obs.beat_first = obs.beat_settled = {
        "mtime_ns": run.host_stop["wall_ns"],
        "size": 10,
        "sha256": "fixture",
        "ticks": [run.host_stop["wall_ns"] - SECOND, run.host_stop["wall_ns"]],
    }
    obs.diagnostics = [
        {
            "category": "partial_output",
            "producer": "agy_stderr",
            "first_mono_ns": 239 * SECOND,
            "last_mono_ns": 241 * SECOND,
        }
    ]
    assert pr.no_child_alive(run, obs, {"heartbeat": BEAT})[1] is None
    obs.diagnostics[0]["first_mono_ns"] = 240 * SECOND + 1
    assert pr.no_child_alive(run, obs, {"heartbeat": BEAT})[1] is None
    assert run.notes["stop_competition"] == ["partial_output"]
    assert run.host_stop["kind"] == pr.CELL_STOP_KIND[cell]
    obs.diagnostics.clear()
    assert pr.no_child_alive(run, obs, {"heartbeat": BEAT})[1] is True
