"""Progress stamp and tool-running markers of an interactive worker's job folder (n7idle).

The worker's own hooks (hooks/ctx_nudge.py) keep two kinds of files in `<job>/`, so `interactive_worker.py wait` and
`status` never read a CLI home: `progress.stamp`, touched at every tool call, and `tool-running.<key>`, which exists
while one tool call runs (PreToolUse creates it; PostToolUse, PostToolUseFailure or the end of the reply remove it). A
long tool call is then progress, never an idle prompt. Only Claude consoles keep markers: Codex and agy have no
PreToolUse hook that can write one here, so for them only the receipts and the agy log count as progress.

Standard library only (hooks run with `python -B -I`); every writer swallows OSError, a hook never fails a tool call.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path

PROGRESS_NAME = "progress.stamp"  # artifact-bound: touched by the worker's hook at every tool call
TOOL_MARK_PREFIX = "tool-running."  # artifact-bound: one running tool call, `tool-running.<key>`
TOOL_KEY_CHARS = 80  # protocol-bound: a key plus the prefix fits any file system's name limit
TOOL_MARK = re.compile(
    r"tool-running\.[A-Za-z0-9_-]{1,80}"
)  # artifact-bound: TOOL_MARK_PREFIX + a sanitized key


def job_dir(value: object) -> Path | None:
    """The job folder a hook was given, or None unless it is an absolute path to an existing directory."""
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    return path if path.is_absolute() and path.is_dir() else None


def touch_progress(job: Path) -> None:
    """Stamp the job's progress file (created when absent). Never raises."""
    with contextlib.suppress(OSError):
        stamp = job / PROGRESS_NAME
        stamp.touch()
        os.utime(stamp, None)


def tool_key(event: Mapping[str, object]) -> str:
    """The file-name key of one tool call: its `tool_use_id` (sanitized), else a digest of the tool name and input,
    which the PreToolUse and PostToolUse events of one call share (not checked live: without `tool_use_id` the digest
    still pairs the two events)."""
    raw = event.get("tool_use_id")
    key = re.sub(r"[^A-Za-z0-9_-]", "_", raw)[:TOOL_KEY_CHARS] if isinstance(raw, str) else ""
    if key:
        return key
    payload = json.dumps(
        [event.get("tool_name"), event.get("tool_input")], sort_keys=True, default=str
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def mark_tool(job: Path, event: Mapping[str, object], *, running: bool) -> None:
    """Create (running) or remove the marker of this tool call; creating an empty file is one atomic step."""
    with contextlib.suppress(OSError):
        marker = job / (TOOL_MARK_PREFIX + tool_key(event))
        if running:
            marker.touch()
        else:
            marker.unlink(missing_ok=True)


def clear_tools(job: Path) -> None:
    """Remove every marker of the job: the Stop hook (the reply ended, so no call of it runs; a call a guard refused
    never reaches PostToolUse) and every launch or resume of a console."""
    with contextlib.suppress(OSError):
        for name in os.listdir(job):
            if TOOL_MARK.fullmatch(name):
                with contextlib.suppress(OSError):
                    (job / name).unlink()


def running_tools(job: Path) -> list[str]:
    """The names of the job's markers; a folder that cannot be listed has none."""
    try:
        return [n for n in os.listdir(job) if TOOL_MARK.fullmatch(n)]
    except OSError:
        return []
