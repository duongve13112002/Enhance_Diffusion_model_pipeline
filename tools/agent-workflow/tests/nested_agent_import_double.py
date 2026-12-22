"""Owned subprocess double for isolated hook import coverage."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS / "hooks"), str(TOOLS)]


def imports(backend: str) -> list[str]:
    profile: dict[str, Any]
    if backend == "agy":
        import agy_guard

        import agy_turn_check

        profile = json.loads((TOOLS / "agy_profiles.json").read_bytes())["runtime"]
        agy_turn_check.review_guard()
        agy_guard.nested_agent_check("echo safe", profile)
    elif backend == "codex":
        import codex_guard

        runtime = json.loads((TOOLS / "codex_profiles.json").read_bytes())["runtime"]
        codex_guard.admit(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "echo safe"},
                "cwd": str(TOOLS.parents[1]),
            },
            {
                "allowed_tools": ["Bash"],
                "root": str(TOOLS.parents[1]),
                "options": runtime["hooks"],
                "nested_agent": runtime,
                # As an interactive worker runs, so the deny-path modules load too.
                "deny_guard": True,
                "deny": [str(TOOLS.parents[1] / "denied-area")],
            },
        )
    else:
        import process_guard
        import tool_guard

        process_guard.read_tool_event = lambda: {
            "tool_name": "Bash",
            "tool_input": {"command": "echo safe"},
        }
        assert tool_guard.main(["--git-mode", "worker", "--nested-only"]) == 0
    files: set[str] = set()
    for module in sys.modules.copy().values():
        source = getattr(module, "__file__", None) if isinstance(module, ModuleType) else None
        if isinstance(source, str) and Path(source).is_relative_to(TOOLS / "hooks"):
            files.add(Path(source).relative_to(TOOLS).as_posix())
    return sorted(files)


if __name__ == "__main__":
    print(json.dumps(imports(sys.argv[1])))
