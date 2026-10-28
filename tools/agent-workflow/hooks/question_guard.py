"""PreToolUse guard for the `ArtifactData` tool (decision 503): a question with options needs verified evidence.

A write into the configured collection (`question_guard.collection`, today `questions`) that creates or replaces a
question with options, as a single `set` or as a `set` inside a `batch`, is refused unless `data.<verified_field>`
is a non-empty list of non-empty strings: one per option, or one for the whole question. Each string is evidence
(`file.py:123`, `decision 148`, `user words`, a quoted test name). An `update` passes unless it sets `options`
(then the same rule applies); updates that only set `status`, `answer` or `pm_status` pass. Reads, other tools and
other collections pass.

Input shape (observed in PM session transcripts, not documented by Claude Code): `tool_input` is
`{action, url, collection, doc_id, data, if_version}`; `action: "batch"` carries `writes: [{op, collection,
doc_id, data, if_version}]`. Fail-open policy: unreadable input, an invalid config or any crash prints nothing
(config errors print one `additionalContext` line) and exits 0; only a malformed question exits 2.
Standard library only (runs with `python -B -I`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_config as gc

TOOL_NAME = "ArtifactData"  # protocol-bound: the tool name Claude Code reports
WRITE_OPS = ("set", "update")  # protocol-bound: the ArtifactData operations that store a document


def read_event() -> str:
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return sys.stdin.read()
    return str(stream.read().decode("utf-8-sig", errors="replace"))


def writes_of(tool_input: dict[str, Any]) -> list[dict[str, Any]]:
    """Every document write of the call: the call itself for `set`/`update`, each item for `batch`."""
    action = tool_input.get("action")
    if action in WRITE_OPS:
        return [{**tool_input, "op": action}]
    items = tool_input.get("writes")
    if action == "batch" and isinstance(items, list):
        return [
            {"collection": tool_input.get("collection"), **w} for w in items if isinstance(w, dict)
        ]
    return []


def problem(write: dict[str, Any], collection: str, field: str) -> str | None:
    """Why this write is refused, or None."""
    if write.get("op") not in WRITE_OPS or write.get("collection") != collection:
        return None
    data = write.get("data")
    if not isinstance(data, dict) or "options" not in data:
        return None
    name = write.get("doc_id") or "?"
    verified = data.get(field)
    if (
        not isinstance(verified, list)
        or not verified
        or not all(isinstance(v, str) and v.strip() for v in verified)
    ):
        return (
            f"question `{name}` has options but `data.{field}` is not a non-empty list of non-empty strings "
            "(evidence such as `file.py:123`, `decision 148`, `user words`)"
        )
    options = data["options"]
    if isinstance(options, list) and len(verified) not in (1, len(options)):
        return (
            f"question `{name}` has {len(options)} options but `data.{field}` has {len(verified)} entries: "
            "give one per option or one for the whole question"
        )
    return None


def main() -> int:
    try:
        event = json.loads(read_event())
        if not isinstance(event, dict) or event.get("tool_name") != TOOL_NAME:
            return 0
        tool_input = event.get("tool_input")
        if not isinstance(tool_input, dict):
            return 0
        try:
            cfg = gc.load()["question_guard"]
        except gc.ConfigError as exc:
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "additionalContext": f"question_guard config invalid: {exc}",
                        }
                    }
                )
            )
            return 0
        if cfg["mode"] == "off":
            return 0
        found = [
            p
            for w in writes_of(tool_input)
            if (p := problem(w, cfg["collection"], cfg["verified_field"]))
        ]
        if not found:
            return 0
        message = "question_guard: " + "; ".join(found)
        if cfg["mode"] == "warn":
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "additionalContext": message,
                        }
                    }
                )
            )
            return 0
        sys.stderr.write("BLOCKED by " + message + "\n")
        return 2
    except Exception:
        return 0


if __name__ == "__main__":
    sys.exit(main())
