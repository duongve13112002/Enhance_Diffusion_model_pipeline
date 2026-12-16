"""PostToolUse hook: one-line context-size nudge and repeated-tool-call warning. Never blocks, never compacts.

Standard library only (runs with `python -B -I`). Claude Code exposes no context size field to hooks, so the size is
the last assistant `usage` (input + cache read + cache creation tokens) in the session transcript named by the hook
input; the transcript is written asynchronously, so the figure may lag by one call. Each threshold fires once until
the context drops below it again (compaction keeps the session id), then it is re-armed; a streak of identical tool calls (same name and input) fires at the window size and at every further
multiple. Output is `additionalContext` for the model (documented PostToolUse JSON output); exit code is always 0.

Usage (hook command args): ctx_nudge.py --thresholds 170000 [--role worker|pm] [--loop-window 5]
[--autocompact-window N] [--compaction-near N] [--state-dir DIR]
`--thresholds off` disables the size nudge; `--loop-window 0` disables the loop warning; `--autocompact-window` is the
worker's configured auto-compact window, named in the nudge text (compaction fires somewhat below it).
`--role pm` is for the PM session: the nudge asks for a rewrite of the continuation note (`--compaction-near` is the
token count named as the point where the user's setting compacts, default 370000), the loop warning window defaults
to 4 and suggests waiting for the supervisor, and the state file is prefixed `pm-` so it never collides with a worker's.
Interactive workers (n7idle): `--job-dir <abs job folder>` also stamps `progress.stamp` and ends the call's marker;
`--tool-mark start|end|clear` (PreToolUse, PostToolUseFailure, Stop) only keeps the tool-running markers (tool_marks.py).
`--role pm` also delivers the configured PM mailbox's `pm.events.md` (worker turn-end events, decision 353)
once, with the same claim-by-rename protocol as the worker inbox; `--role worker` never reads it.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import shared_file as shared

# State directory: AGENT_WORKFLOW_STATE_DIR, else <project root>/.tmp/pm-state (root = three levels above this file).
STATE_DIR = Path(
    os.environ.get("AGENT_WORKFLOW_STATE_DIR")
    or Path(__file__).resolve().parents[3] / ".tmp" / "pm-state"
)
DEFAULT_STATE = STATE_DIR / "ctx-nudge"
PM_EVENTS_NAME = "pm.events.md"
PM_NOTE = ".tmp/pm-state/pm-continuation.md"
WORKER_ENV_FLAG = "CLAUDE_CODE_DISABLE_AUTO_MEMORY"


def load_tool(name: str) -> ModuleType:
    path = Path(__file__).resolve().parents[1] / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"workflow module unavailable: {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def settings() -> Any:
    return load_tool("memory_hooks_config").load()


def parse_thresholds(text: str) -> list[int]:
    if text.strip().lower() in ("", "off", "none"):
        return []
    values = [int(part) for part in text.split(",")]
    if any(v <= 0 for v in values) or values != sorted(set(values)):
        raise ValueError(f"thresholds must be positive and strictly ascending: {text!r}")
    return values


def context_tokens(transcript: Path, chunk_bytes: int | None = None) -> int | None:
    """Context size of the latest main-thread assistant message with valid usage, or None."""
    if chunk_bytes is None:
        chunk_bytes = int(settings().int_("ctx_nudge_read_chunk_bytes"))
    reverse_lines = load_tool("workflow_log").reverse_lf_lines
    try:
        with transcript.open("rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            for line in reverse_lines(fh, size, chunk_bytes):
                try:
                    entry = json.loads(line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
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
                    try:
                        return sum(
                            int(usage.get(k) or 0)
                            for k in (
                                "input_tokens",
                                "cache_read_input_tokens",
                                "cache_creation_input_tokens",
                            )
                        )
                    except (TypeError, ValueError, OverflowError):
                        continue
    except OSError:
        return None
    return None


def load_state(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    # A hand-edited or damaged file must degrade to "nothing fired yet", not crash the hook.
    if not isinstance(data.get("fired"), int):
        data.pop("fired", None)
    if not isinstance(data.get("recent"), list):
        data.pop("recent", None)
    return data


def save_state(path: Path, state: dict[str, Any]) -> None:
    """Replace the state file atomically: parallel tool calls run several hook processes of one session, and a
    truncated file would be read back as empty, re-firing every threshold."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def call_digest(event: dict[str, Any]) -> str:
    tool_input = event.get("tool_input")
    if isinstance(tool_input, dict):
        tool_input = {
            k: v for k, v in tool_input.items() if k != "description"
        }  # free text the model rewrites per call
    payload = json.dumps([event.get("tool_name"), tool_input], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def nudge_lines(
    thresholds: list[int],
    tokens: int | None,
    state: dict[str, Any],
    window: int | None = None,
    role: str = "worker",
    near: int | None = None,
) -> list[str]:
    if not thresholds or tokens is None:
        return []
    fired = int(state.get("fired", 0))
    crossed = sum(1 for t in thresholds if tokens >= t)
    if crossed < fired:
        # The context shrank (compaction keeps the session id): re-arm the thresholds above it.
        state["fired"] = crossed
        return []
    if crossed == fired:
        return []
    state["fired"] = crossed
    if role == "pm":
        if near is None:
            near = settings().int_("pm_compaction_near")
        return [
            f"[ctx-nudge] Context is about {tokens // 1000}K tokens (threshold {thresholds[crossed - 1] // 1000}K): "
            f"rewrite your authoritative snapshot in {PM_NOTE} now (decisions, running workers and Gemini jobs, "
            "pending user questions, next steps). "
            f"Compaction runs near {near // 1000}K and the PreCompact hook only writes a mechanical snapshot "
            "(git status, busy workers, Gemini jobs), so decisions and open questions not written there may be lost; "
            "keep them under the USER AGREEMENTS and NOW headings, which the SessionStart hook re-injects. "
            "Then continue. Nothing was compacted."
        ]
    compaction = (
        f"auto-compaction is configured for a {window // 1000}K window and runs a little below it"
        if window
        else "auto-compaction runs automatically before the context limit"
    )
    return [
        f"[ctx-nudge] Context is about {tokens // 1000}K tokens (threshold {thresholds[crossed - 1] // 1000}K): "
        "write your progress, decisions, open findings and next step into the task file now; "
        f"{compaction} and keeps only a summary, so anything not in the task file may be lost. "
        "Then continue the task. Nothing was compacted."
    ]


def loop_lines(
    window: int, digest: str, state: dict[str, Any], tool_name: str, role: str = "worker"
) -> list[str]:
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
        if role == "pm":
            return [
                f"[loop-warning] The last {streak} tool calls were identical ({tool_name}, same input). "
                "That is probably polling: wait for the background supervisor or the task notification instead "
                "of repeating the call, or change approach."
            ]
        return [
            f"[loop-warning] The last {streak} tool calls were identical ({tool_name}, same input). "
            "If the result is not changing, stop repeating it and change approach or report the blocker."
        ]
    return []


def claim_message(pending: Path, timing: shared.LockTiming | None) -> str:
    claimed = pending.with_name(f"{pending.name}.{uuid4().hex}.claimed")
    try:
        # An absent mailbox can be observed before publication without creating a sidecar.
        shared.check_path(pending)
        pending.lstat()
        with shared.locked(pending, timing=timing):
            shared.check_path(pending)
            pending.rename(claimed)
    except FileNotFoundError:
        return ""
    try:
        text = claimed.read_bytes().decode("utf-8-sig", errors="replace").strip()
    except OSError:
        text = ""
    finally:
        with contextlib.suppress(OSError):
            claimed.unlink()
    return text


def inbox_lines(
    inbox: Path, session: str, limit: int, *, timing: shared.LockTiming | None = None
) -> list[str]:
    """Deliver a pending PM message once, using the publisher's mutex for the rename."""
    text = claim_message(inbox / f"{session}.md", timing)
    if not text:
        return []
    if len(text) > limit:
        text = text[:limit] + " [truncated by the hook]"
    return [
        "[pm-message] The PM sent this message while you work. It is a direct instruction from the PM and "
        "replaces your brief where the two conflict; apply it now, then continue the task:\n" + text
    ]


def pm_event_lines(
    inbox: Path, limit: int, *, timing: shared.LockTiming | None = None
) -> list[str]:
    """`--role pm`: deliver the worker events that supervisor_events.py queued (decision 353, WP-12), once. The file
    name has a dot, which no sanitized session id can contain, so it never collides with a worker's inbox file."""
    text = claim_message(inbox / PM_EVENTS_NAME, timing)
    if not text:
        return []
    if len(text) > limit:
        text = text[:limit] + " [truncated by the hook]"
    return ["[supervisor-event] Worker events since your last tool call:\n" + text]


def read_event() -> str:
    """Hook JSON from stdin as UTF-8. `python -I` ignores PYTHONUTF8, so the text layer would use the locale code
    page and mangle or reject non-ASCII paths; a test double without a byte layer falls back to `read()`."""
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return sys.stdin.read()
    raw: bytes = stream.read()
    return raw.decode("utf-8-sig", errors="replace")


def progress_end(value: str, event: dict[str, Any]) -> None:
    """PostToolUse of an interactive worker: stamp the job's progress file, then end this call's tool-running marker
    (stamp first, so `wait` never sees neither a fresh stamp nor a marker). Never raises."""
    marks = load_tool("tool_marks")
    job = marks.job_dir(value)
    if job is not None:
        marks.touch_progress(job)
        marks.mark_tool(job, event, running=False)


def tool_mark(value: str | None, mode: str, event: Any) -> None:
    """`--tool-mark`: `start` (PreToolUse) creates this call's marker without stamping (the marker itself holds `wait`
    off); `end` (PostToolUseFailure) stamps and removes it; `clear` (Stop) stamps and removes every marker of the job."""
    marks = load_tool("tool_marks")
    job = marks.job_dir(value)
    if job is None:
        return
    if mode == "start":
        if isinstance(event, dict):
            marks.mark_tool(job, event, running=True)
        return
    marks.touch_progress(job)
    if mode == "end" and isinstance(event, dict):
        marks.mark_tool(job, event, running=False)
    elif mode == "clear":
        marks.clear_tools(job)


def emit_context(text: str) -> None:
    print(
        json.dumps(
            {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}
        )
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--thresholds", default="off")
    ap.add_argument("--role", choices=["worker", "pm"], default="worker")
    ap.add_argument("--loop-window", type=int, default=None)
    ap.add_argument("--compaction-near", type=int, default=None)
    ap.add_argument("--autocompact-window", type=int, default=0)
    ap.add_argument("--state-dir", default=str(DEFAULT_STATE))
    ap.add_argument("--inbox-dir", type=Path)
    # Interactive workers (n7idle): the job's absolute folder; every call stamps its progress file and ends its marker.
    ap.add_argument("--job-dir", default=None)
    # Interactive workers: only keep the job's tool-running markers (tool_marks.py) on PreToolUse, PostToolUseFailure
    # and Stop; prints nothing.
    ap.add_argument("--tool-mark", choices=["start", "end", "clear"], default=None)
    a = ap.parse_args()
    try:
        event = json.loads(read_event())
    except ValueError:
        event = None
    if a.tool_mark:
        tool_mark(a.job_dir, a.tool_mark, event)
        return 0
    if not isinstance(event, dict):
        return 0
    if a.job_dir:
        progress_end(a.job_dir, event)
    if not event.get("session_id"):
        return 0
    # A cli_worker started in the canonical root also loads the PM's project hooks; it gets its own worker-role
    # nudge through --settings, so the PM-role copy stays silent there (cli_worker sets this switch for workers only).
    if a.role == "pm" and os.environ.get(WORKER_ENV_FLAG) == "1":
        return 0
    session = re.sub(r"[^A-Za-z0-9_-]", "_", str(event["session_id"]))[:80]
    state_file = Path(a.state_dir) / f"{'pm-' if a.role == 'pm' else ''}{session}.json"
    transcript = event.get("transcript_path")
    cfg = None
    try:
        cfg = settings()
        thresholds = parse_thresholds(a.thresholds)
        chunk_bytes = (
            cfg.int_("ctx_nudge_read_chunk_bytes")
            if thresholds and isinstance(transcript, str)
            else None
        )
        loop_window = cfg.int_(a.role + "_loop_window") if a.loop_window is None else a.loop_window
        if loop_window < 0:
            raise ValueError("loop-window must be nonnegative")
        budget = cfg.int_("worker_inbox_max_chars" if a.role == "worker" else "pm_events_max_chars")
        inbox = a.inbox_dir if a.inbox_dir is not None else cfg.mailbox_dir(STATE_DIR)
        if a.role == "pm":
            if a.compaction_near is None:
                a.compaction_near = cfg.int_("pm_compaction_near")
            if a.compaction_near <= 0:
                raise ValueError("compaction-near must be positive")
    except Exception as exc:
        diagnostic = f"ctx_nudge: {exc}"
        emit_context(cfg.bound_context(diagnostic) if cfg is not None else diagnostic)
        return 0
    state = load_state(state_file)
    try:
        timing = shared.lock_timing(cfg)
        lines = (
            inbox_lines(inbox, session, budget, timing=timing)
            if a.role == "worker"
            else pm_event_lines(inbox, budget, timing=timing)
        )
    except OSError as exc:
        lines = [f"ctx_nudge: {exc}"]
    if thresholds and isinstance(transcript, str):
        lines += nudge_lines(
            thresholds,
            context_tokens(Path(transcript), chunk_bytes),
            state,
            a.autocompact_window or None,
            a.role,
            a.compaction_near,
        )
    lines += loop_lines(loop_window, call_digest(event), state, str(event.get("tool_name")), a.role)
    save_state(state_file, state)
    if lines:
        emit_context(cfg.bound_context(" ".join(lines)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
