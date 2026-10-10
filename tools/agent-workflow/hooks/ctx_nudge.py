"""PostToolUse hook: one-line context-size nudge and repeated-tool-call warning. Never blocks, never compacts.

Standard library only (runs with `python -B -I`). Claude Code exposes no context size field to hooks, so the size is
the last assistant `usage` (input + cache read + cache creation tokens) in the session transcript named by the hook
input; the transcript is written asynchronously, so the figure may lag by one call. Each threshold fires once per
session; a streak of identical tool calls (same name and input) fires at the window size and at every further
multiple. Output is `additionalContext` for the model (documented PostToolUse JSON output); exit code is always 0.

Usage (hook command args): ctx_nudge.py --thresholds 120000,150000 [--loop-window 5] [--state-dir DIR]
`--thresholds off` disables the size nudge; `--loop-window 0` disables the loop warning.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

TAIL_BYTES = 262144
# State directory: AGENT_WORKFLOW_STATE_DIR, else <project root>/.tmp/pm-state (root = three levels above this file).
STATE_DIR = Path(
    os.environ.get("AGENT_WORKFLOW_STATE_DIR")
    or Path(__file__).resolve().parents[3] / ".tmp" / "pm-state"
)
DEFAULT_STATE = STATE_DIR / "ctx-nudge"


def parse_thresholds(text: str) -> list[int]:
    if text.strip().lower() in ("", "off", "none"):
        return []
    values = [int(part) for part in text.split(",")]
    if any(v <= 0 for v in values) or values != sorted(set(values)):
        raise ValueError(f"thresholds must be positive and strictly ascending: {text!r}")
    return values


def context_tokens(transcript: Path) -> int | None:
    """Context size of the latest main-thread assistant message in the transcript tail, or None."""
    try:
        with transcript.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - TAIL_BYTES))
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get("message") if isinstance(entry, dict) else None
        if (
            not isinstance(message, dict)
            or message.get("role") != "assistant"
            or entry.get("isSidechain")
        ):
            continue
        usage = message.get("usage")
        if isinstance(usage, dict):
            return sum(
                int(usage.get(k) or 0)
                for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
            )
    return None


def load_state(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def call_digest(event: dict[str, Any]) -> str:
    tool_input = event.get("tool_input")
    if isinstance(tool_input, dict):
        tool_input = {
            k: v for k, v in tool_input.items() if k != "description"
        }  # free text the model rewrites per call
    payload = json.dumps([event.get("tool_name"), tool_input], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def nudge_lines(thresholds: list[int], tokens: int | None, state: dict[str, Any]) -> list[str]:
    if not thresholds or tokens is None:
        return []
    fired = int(state.get("fired", 0))
    crossed = sum(1 for t in thresholds if tokens >= t)
    if crossed <= fired:
        return []
    state["fired"] = crossed
    last = crossed == len(thresholds)
    advice = (
        "write your state into the task file now and expect to be retired after this task"
        if last
        else "finish the current step and keep the handoff state current"
    )
    return [
        f"[ctx-nudge] Context is about {tokens // 1000}K tokens (threshold {thresholds[crossed - 1] // 1000}K): {advice}. "
        "Nothing was compacted."
    ]


def loop_lines(window: int, digest: str, state: dict[str, Any], tool_name: str) -> list[str]:
    if window <= 0:
        return []
    recent = [*state.get("recent", []), digest][-max(window * 4, window) :]
    state["recent"] = recent
    streak = 0
    for d in reversed(recent):
        if d != digest:
            break
        streak += 1
    state["streak"] = streak
    if streak >= window and streak % window == 0:
        return [
            f"[loop-warning] The last {streak} tool calls were identical ({tool_name}, same input). "
            "If the result is not changing, stop repeating it and change approach or report the blocker."
        ]
    return []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--thresholds", default="off")
    ap.add_argument("--loop-window", type=int, default=5)
    ap.add_argument("--state-dir", default=str(DEFAULT_STATE))
    a = ap.parse_args()
    try:
        thresholds = parse_thresholds(a.thresholds)
        event = json.loads(sys.stdin.read())
    except ValueError:
        return 0
    if not isinstance(event, dict) or not event.get("session_id"):
        return 0
    session = re.sub(r"[^A-Za-z0-9_-]", "_", str(event["session_id"]))[:80]
    state_file = Path(a.state_dir) / f"{session}.json"
    state = load_state(state_file)
    lines: list[str] = []
    transcript = event.get("transcript_path")
    if thresholds and isinstance(transcript, str):
        lines += nudge_lines(thresholds, context_tokens(Path(transcript)), state)
    lines += loop_lines(a.loop_window, call_digest(event), state, str(event.get("tool_name")))
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass
    if lines:
        sys.stdout.write(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": " ".join(lines),
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
