"""SessionStart hook for the PM session: re-inject the user agreements and report live-document budgets.

Runs on `startup`, `resume` and `compact` (configured by the settings matcher). Reads the hook JSON on stdin and prints
documented SessionStart JSON output (`hookSpecificOutput.additionalContext`) with:
- the PM continuation note sections whose heading starts with one of `INJECT_HEADINGS` (bounded by `MAX_INJECT_CHARS`),
  so the agreements reach the context even if the PM forgets to read the note after a compaction;
- every live document over its character budget in `doc_budgets.json` (project files, the PM continuation note and the
  PM memory directory next to the session transcript).
Sessions that are cli_worker workers (recorded session id, or the worker-only auto-memory switch) are skipped.
Standard library only (runs with `python -B -I`); never blocks, always exits 0.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = Path(os.environ.get("AGENT_WORKFLOW_STATE_DIR") or ROOT / ".tmp" / "pm-state")
NOTE_NAME = "pm-continuation.md"
BUDGETS = Path(__file__).resolve().parents[1] / "doc_budgets.json"
INJECT_HEADINGS = ("## USER AGREEMENTS", "## NOW")
# Bound on injected text: the note sections are meant to be short; a longer one is cut and flagged.
MAX_INJECT_CHARS = 8000
WORKER_ENV_FLAG = "CLAUDE_CODE_DISABLE_AUTO_MEMORY"


def load_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def read_event() -> str:
    """Hook JSON from stdin as UTF-8. `python -I` ignores PYTHONUTF8, so the text layer would use the locale code
    page and mangle or reject non-ASCII paths; a test double without a byte layer falls back to `read()`."""
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return sys.stdin.read()
    return stream.read().decode("utf-8-sig", errors="replace")


def is_worker(session: object) -> bool:
    if os.environ.get(WORKER_ENV_FLAG) == "1":
        return True
    data = load_json(STATE / "cli-workers.json")
    if not isinstance(data, dict) or not session:
        return False
    workers = data.get("workers", data)
    return isinstance(workers, dict) and any(
        isinstance(w, dict) and w.get("session_id") == session for w in workers.values()
    )


def note_sections(text: str) -> str:
    """Return the sections whose `## ` heading starts with one of INJECT_HEADINGS, in note order."""
    out: list[str] = []
    keep = False
    for line in text.split(
        "\n"
    ):  # not splitlines(): a raw U+2028 in the PM's text must not start a fake heading
        if line.startswith("## "):
            keep = line.startswith(INJECT_HEADINGS)
        if keep:
            out.append(line)
    joined = "\n".join(out).strip()
    if len(joined) > MAX_INJECT_CHARS:
        joined = (
            joined[:MAX_INJECT_CHARS]
            + f"\n[cut at {MAX_INJECT_CHARS} characters: the section is over budget]"
        )
    return joined


def over_budget(memory_dir: Path | None) -> list[str]:
    spec = load_json(BUDGETS)
    if not isinstance(spec, dict):
        return [f"budget file unreadable: {BUDGETS.name}"]
    found: list[str] = []
    targets: list[tuple[str, Path, int]] = []
    project = spec.get("project")
    for rel, limit in project.items() if isinstance(project, dict) else ():
        if isinstance(limit, int):
            targets.append((rel, ROOT / rel, limit))
    note_limit = spec.get("pm_note")
    if isinstance(note_limit, int):
        targets.append((f".tmp/pm-state/{NOTE_NAME}", STATE / NOTE_NAME, note_limit))
    memory = spec.get("memory")
    memory = memory if isinstance(memory, dict) else {}
    if memory_dir is not None and memory_dir.is_dir():
        index_limit, topic_limit = memory.get("index"), memory.get("topic")
        for path in sorted(memory_dir.glob("*.md")):
            limit = index_limit if path.name == "MEMORY.md" else topic_limit
            if isinstance(limit, int):
                targets.append((f"memory/{path.name}", path, limit))
    for label, path, limit in targets:
        try:
            size = len(path.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
        if size > limit:
            found.append(f"{label} {size} > {limit} characters")
    return found


def main() -> int:
    try:
        event = json.loads(read_event() or "{}")
    except ValueError:
        event = {}
    if not isinstance(event, dict) or is_worker(event.get("session_id")):
        return 0
    transcript = event.get("transcript_path")
    memory_dir = (
        Path(transcript).parent / "memory" if isinstance(transcript, str) and transcript else None
    )
    parts: list[str] = []
    try:
        # utf-8-sig: an editor (Notepad, PowerShell 5.1 `Set-Content`) may have saved the note with a BOM, which
        # would otherwise glue to the first heading; errors="replace": a stray byte must not drop the agreements.
        sections = note_sections(
            (STATE / NOTE_NAME).read_text(encoding="utf-8-sig", errors="replace")
        )
    except OSError:
        sections = ""
    source = event.get("source", "?")
    if sections:
        parts.append(
            f"Session start ({source}). The PM continuation note .tmp/pm-state/{NOTE_NAME} records these "
            f"user agreements and current state:\n{sections}"
        )
    else:
        parts.append(
            f"Session start ({source}). The PM continuation note has no agreements or NOW section."
        )
    try:
        budgets = over_budget(memory_dir)
    except (
        Exception
    ) as exc:  # the agreements above must reach the session even if the budget check breaks
        budgets = [f"budget check failed: {type(exc).__name__}"]
    if budgets:
        parts.append(
            "Live documents over their size budget (decision 165): " + "; ".join(budgets) + "."
        )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": "\n\n".join(parts),
                }
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
