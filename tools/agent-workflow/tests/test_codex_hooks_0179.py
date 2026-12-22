"""Codex 0.179.0 hook contract; every payload is built from the declared schema, never captured from a live CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_codex_hooks import Admission, admitted, hook_event, invoke, world  # noqa: F401 (fixtures)


@pytest.mark.parametrize("kind", ["PreToolUse", "PostToolUse", "Stop"])
def test_every_declared_0179_field_but_the_subagent_ones_is_admitted(
    admitted: Admission,  # noqa: F811 (the imported fixture)
    kind: str,
) -> None:
    """A sibling project reported ``tool_target_is_remote: false`` on a live 0.179.0 apply_patch call."""
    path = Path(__file__).with_name("fixtures") / "hook-inputs.codex-0.179.0.json"
    contract = json.loads(path.read_text("utf-8"))[kind]
    cwd = admitted[0]["cwd"]
    call = hook_event(admitted, kind)
    assert set(call) == set(contract["required"])
    values = {
        "parent_tool_use_id": "call_outer",
        "review_only": False,
        "tool_target_is_remote": False,
        "workspace_cwd": cwd,
        "workspace_roots": [cwd],
    }
    declared = set(contract["properties"]) - set(call) - {"agent_id", "agent_type"}
    call.update({field: values[field] for field in declared})
    reply = invoke(admitted, call, kind)
    assert kind == "Stop" or reply == {}
