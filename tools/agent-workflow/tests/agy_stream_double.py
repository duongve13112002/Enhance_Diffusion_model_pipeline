"""Labelled test double only: writes agy stream-json text and hook receipts. No provider, shell, hook or sandbox.

It stands in for what a real turn leaves behind (the stream on stdout and the Pre/PostToolUse receipt files), so the
host-side binding can be tested offline. It is never evidence that a real agy build emits this shape; the probe
tasks (A1, A2, A6) measure that."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import agy_backend as _backend  # noqa: E402 - loads the staged module set by name

tc = _backend.module("agy_turn_check")

CONV = "11111111-1111-4111-8111-111111111111"
INSTALL = "a" * 32


def step_event(
    index: int, tool: str, args: dict[str, Any], state: str = "DONE", conv: str = CONV
) -> dict[str, Any]:
    return {
        "event": "step_update",
        "step_update": {
            "conversation_id": conv,
            "step_index": index,
            "step_type": "tool",
            "tool_name": tool,
            "tool_info": {"name": tool, "parameters": args},
            "state": state,
        },
    }


def stream_text(
    steps: list[dict[str, Any]],
    *,
    response: str = "done",
    status: str = "SUCCESS",
    conv: str = CONV,
    denied: list[Any] | None = None,
    usage: dict[str, int] | None = None,
    results: int = 1,
) -> str:
    events: list[dict[str, Any]] = [{"event": "init", "conversation_id": conv}, *steps]
    result: dict[str, Any] = {
        "status": status,
        "response": response,
        "conversation_id": conv,
        "denied_actions": [] if denied is None else denied,
    }
    if usage is not None:
        result["usage"] = usage
    events += [{"event": "result", "result": result}] * results
    return "\n".join(json.dumps(e) for e in events) + "\n"


def write_pre(
    receipts: Path,
    index: int,
    tool: str,
    args: dict[str, Any],
    *,
    install: str = INSTALL,
    decision: str = "allow",
    reason: str = "",
    call: str | None = None,
    conv: str = CONV,
) -> None:
    tc.review_guard().write_receipt(
        receipts,
        {
            "event": "PreToolUse",
            "install_id": install,
            "conversation_id": conv,
            "step": index,
            "call_id": call or f"call-{index}",
            "tool": tool,
            "args": args,
            "decision": decision,
            "reason": reason,
        },
    )


def write_post(
    receipts: Path,
    index: int,
    tool: str,
    args: dict[str, Any],
    *,
    install: str = INSTALL,
    call: str | None = None,
    conv: str = CONV,
    check: str = "ok",
) -> None:
    tc.review_guard().write_receipt(
        receipts,
        {
            "event": "PostToolUse",
            "install_id": install,
            "conversation_id": conv,
            "step": index,
            "call_id": call or f"call-{index}",
            "tool": tool,
            "args": args,
            "check": check,
        },
    )


def allowed_step(
    receipts: Path, index: int, tool: str, args: dict[str, Any], **kw: Any
) -> dict[str, Any]:
    """One allowed, finished tool call: its Pre and Post receipts plus the stream step."""
    install = kw.pop("install", INSTALL)
    write_pre(receipts, index, tool, args, install=install, **kw)
    write_post(receipts, index, tool, args, install=install, **kw)
    return step_event(index, tool, args)


def denied_step(
    receipts: Path, index: int, tool: str, args: dict[str, Any], reason: str, state: str = "ERROR"
) -> dict[str, Any]:
    write_pre(receipts, index, tool, args, decision="deny", reason=reason)
    return step_event(index, tool, args, state=state)
